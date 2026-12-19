"""Pydantic schemas and payload contracts for the Interactive Discovery Canvas."""
from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

CanvasPhase = Literal["inception", "system_design"]
DiagramKind = Literal["flowchart", "dfd", "uml", "architecture", "deployment", "freeform"]
SemanticNodeKind = Literal[
    "process",
    "actor",
    "store",
    "decision",
    "module",
    "external",
    "runtime",
    "note",
]
EdgeStyle = Literal["solid", "dashed"]
FeatureStatus = Literal["open", "agreed", "deferred", "rejected"]
CardKind = Literal["analogy", "tradeoff", "inspiration", "phase_transition", "vault_ready"]
CardStatus = Literal["proposed", "adopted", "skipped"]

_VALID_NODE_KINDS = {"process", "actor", "store", "decision", "module", "external", "runtime", "note"}
_VALID_FEATURE_STATUSES = {"open", "agreed", "deferred", "rejected"}
_NODE_KIND_SYNONYMS: dict[str, str] = {
    "user": "actor",
    "customer": "actor",
    "student": "actor",
    "tutor": "actor",
    "admin": "actor",
    "role": "actor",
    "person": "actor",
    "client": "actor",
    "db": "store",
    "database": "store",
    "storage": "store",
    "cache": "store",
    "datastore": "store",
    "table": "store",
    "branch": "decision",
    "check": "decision",
    "condition": "decision",
    "gateway": "decision",
    "service": "module",
    "component": "module",
    "api": "module",
    "backend": "module",
    "frontend": "module",
    "ui": "module",
    "screen": "module",
    "page": "module",
    "third_party": "external",
    "external_entity": "external",
    "provider": "external",
    "webhook": "external",
    "server": "runtime",
    "cloud": "runtime",
    "worker": "runtime",
    "container": "runtime",
    "comment": "note",
    "sticky": "note",
    "step": "process",
    "action": "process",
    "task": "process",
}


def slug_semantic_id(raw: str, fallback: str = "item") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (raw or "").strip().lower()).strip("_-")
    return (cleaned or fallback)[:64]


def humanize_semantic_label(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return "Step"
    if " " not in text and ("_" in text or "-" in text):
        return " ".join(part.capitalize() for part in re.split(r"[_-]+", text) if part)[:120]
    return text[:120]


def maybe_parse_json_list(val: Any) -> Any:
    if isinstance(val, str):
        stripped = val.strip()
        if stripped.startswith("["):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    return parsed
            except ValueError:
                return val
        if stripped:
            return [stripped]
        return []
    return val


def infer_semantic_node_kind(raw_id: str, label: str, explicit_kind: str | None = None) -> SemanticNodeKind:
    """Resolve an explicit semantic node kind or known synonym, defaulting to `process` without regex overrides."""
    cleaned_kind = (explicit_kind or "").strip().lower()
    if cleaned_kind in _VALID_NODE_KINDS:
        return cleaned_kind  # type: ignore[return-value]
    if cleaned_kind in _NODE_KIND_SYNONYMS:
        return _NODE_KIND_SYNONYMS[cleaned_kind]  # type: ignore[return-value]
    return "process"


class SemanticNode(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=120)
    kind: SemanticNodeKind = "process"
    description: str = Field(default="", max_length=500)
    group_id: str | None = Field(default=None, max_length=64)
    graph_node_uuid: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _coerce_node(cls, data: Any) -> Any:
        if isinstance(data, str):
            raw = data.strip()
            nid = slug_semantic_id(raw, "node")
            lbl = humanize_semantic_label(raw)
            return {
                "id": nid,
                "label": lbl,
                "kind": infer_semantic_node_kind(nid, lbl, None),
            }
        if isinstance(data, dict):
            d = dict(data)
            label = str(d.get("label") or d.get("name") or d.get("title") or d.get("text") or d.get("id") or "Step").strip()
            raw_id = str(d.get("id") or label).strip()
            raw_kind = str(d.get("kind") or d.get("type") or "").strip().lower()
            nid = slug_semantic_id(raw_id, "node")
            lbl = humanize_semantic_label(label)
            if raw_kind in _VALID_NODE_KINDS:
                resolved_kind: SemanticNodeKind = raw_kind  # type: ignore[assignment]
            elif raw_kind in _NODE_KIND_SYNONYMS:
                resolved_kind = _NODE_KIND_SYNONYMS[raw_kind]  # type: ignore[assignment]
            else:
                resolved_kind = "process"
            d["id"] = nid
            d["label"] = lbl
            d["kind"] = resolved_kind
            if d.get("description") is None:
                d["description"] = ""
            else:
                d["description"] = str(d["description"])[:500]
            if d.get("group_id") is not None:
                gid = str(d["group_id"]).strip()
                d["group_id"] = slug_semantic_id(gid, "frame") if gid else None
            return d
        return data


class SemanticEdge(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    source: str = Field(..., min_length=1, max_length=64)
    target: str = Field(..., min_length=1, max_length=64)
    label: str = Field(default="", max_length=80)
    style: EdgeStyle = "solid"

    @model_validator(mode="before")
    @classmethod
    def _coerce_edge(cls, data: Any) -> Any:
        if isinstance(data, str):
            # Support "my-node -> other-node", "a --> b : label", "a -> b (label)"
            m = re.match(r"^\s*([A-Za-z0-9_.-]+)\s*-+>\s*([A-Za-z0-9_.-]+)(?:\s*(?::|\()\s*([^\)]+?)\)?\s*)?$", data.strip())
            if m:
                src = slug_semantic_id(m.group(1), "")
                dst = slug_semantic_id(m.group(2), "")
                if src and dst:
                    lbl = (m.group(3) or "").strip()[:80]
                    return {"id": slug_semantic_id(f"{src}_to_{dst}", "edge"), "source": src, "target": dst, "label": lbl}
        if isinstance(data, (list, tuple)) and len(data) >= 2:
            src = slug_semantic_id(str(data[0]), "")
            dst = slug_semantic_id(str(data[1]), "")
            lbl = str(data[2]).strip()[:80] if len(data) >= 3 and data[2] is not None else ""
            return {"id": slug_semantic_id(f"{src}_to_{dst}", "edge"), "source": src, "target": dst, "label": lbl}
        if isinstance(data, dict):
            d = dict(data)
            raw_src = str(d.get("source") or d.get("from") or d.get("src") or d.get("from_id") or "").strip()
            raw_dst = str(d.get("target") or d.get("to") or d.get("dst") or d.get("to_id") or d.get("target_id") or "").strip()
            src = slug_semantic_id(raw_src, "") if raw_src else ""
            dst = slug_semantic_id(raw_dst, "") if raw_dst else ""
            d["source"] = src
            d["target"] = dst
            d["id"] = slug_semantic_id(str(d.get("id") or f"{src}_to_{dst}"), "edge")
            d["label"] = str(d.get("label") or "")[:80]
            raw_style = str(d.get("style") or "solid").strip().lower()
            d["style"] = "dashed" if raw_style in ("dashed", "dotted") else "solid"
            return d
        return data


class SemanticFrame(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=100)

    @model_validator(mode="before")
    @classmethod
    def _coerce_frame(cls, data: Any) -> Any:
        if isinstance(data, str):
            raw = data.strip()
            return {"id": slug_semantic_id(raw, "frame"), "label": humanize_semantic_label(raw)[:100]}
        if isinstance(data, dict):
            d = dict(data)
            label = str(d.get("label") or d.get("title") or d.get("name") or d.get("id") or "Group").strip()
            d["id"] = slug_semantic_id(str(d.get("id") or label), "frame")
            d["label"] = humanize_semantic_label(label)[:100]
            return d
        return data


class SemanticBoardPatch(BaseModel):
    board_uuid: str
    direction: Literal["LR", "TB"] = "LR"
    upsert_frames: list[SemanticFrame] = Field(default_factory=list)
    upsert_nodes: list[SemanticNode] = Field(default_factory=list)
    upsert_edges: list[SemanticEdge] = Field(default_factory=list)
    remove_ids: list[str] = Field(default_factory=list)
    summary: str = Field(default="", max_length=400)


class CanvasUserDelta(BaseModel):
    added: list[str] = Field(default_factory=list)
    renamed: list[str] = Field(default_factory=list)
    deleted: list[str] = Field(default_factory=list)
    moved_count: int = 0


class CanvasDigest(BaseModel):
    board_uuid: str | None = None
    nodes: list[SemanticNode] = Field(default_factory=list)
    edges: list[SemanticEdge] = Field(default_factory=list)
    frames: list[SemanticFrame] = Field(default_factory=list)
    direction: Literal["LR", "TB"] = "LR"
    has_unlabeled_freehand: bool = False
    user_delta: CanvasUserDelta = Field(default_factory=CanvasUserDelta)


class FeatureItem(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    title: str = Field(..., min_length=1, max_length=140)
    description: str = Field(default="", max_length=400)
    status: FeatureStatus = "open"

    @model_validator(mode="before")
    @classmethod
    def _coerce_feature(cls, data: Any) -> Any:
        if isinstance(data, str):
            raw = data.strip()
            return {"id": slug_semantic_id(raw, "feat"), "title": raw[:140], "status": "open"}
        if isinstance(data, dict):
            d = dict(data)
            title = str(d.get("title") or d.get("name") or d.get("label") or d.get("id") or "Feature").strip()
            d["id"] = slug_semantic_id(str(d.get("id") or title), "feat")
            d["title"] = title[:140]
            d["description"] = str(d.get("description") or "")[:400]
            raw_status = str(d.get("status") or "open").strip().lower()
            d["status"] = raw_status if raw_status in _VALID_FEATURE_STATUSES else "open"
            return d
        return data


class AnalogyOption(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=120)
    reference_product: str = Field(default="", max_length=120)
    description: str = Field(default="", max_length=400)
    recommended: bool = False

    @model_validator(mode="before")
    @classmethod
    def _coerce_analogy_opt(cls, data: Any) -> Any:
        if isinstance(data, str):
            raw = data.strip()
            rec = bool(re.search(r"[\(\[]\s*recommended\s*[\)\]]", raw, re.IGNORECASE))
            clean_lbl = re.sub(r"\s*[\(\[]\s*recommended\s*[\)\]]\s*", " ", raw, flags=re.IGNORECASE).strip()
            return {"id": slug_semantic_id(clean_lbl or raw, "opt"), "label": (clean_lbl or raw)[:120], "recommended": rec}
        if isinstance(data, dict):
            d = dict(data)
            raw_lbl = str(d.get("label") or d.get("name") or d.get("title") or d.get("reference_product") or "Option").strip()
            has_tag = bool(re.search(r"[\(\[]\s*recommended\s*[\)\]]", raw_lbl, re.IGNORECASE))
            lbl = re.sub(r"\s*[\(\[]\s*recommended\s*[\)\]]\s*", " ", raw_lbl, flags=re.IGNORECASE).strip() or raw_lbl
            d["id"] = slug_semantic_id(str(d.get("id") or lbl), "opt")
            d["label"] = lbl[:120]
            d["reference_product"] = str(d.get("reference_product") or "")[:120]
            d["description"] = str(d.get("description") or "")[:400]
            d["recommended"] = bool(d.get("recommended", d.get("is_recommended", False))) or has_tag
            return d
        return data


class TradeoffOption(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=120)
    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)
    cost_tier: str = Field(default="", max_length=80)
    recommended: bool = False

    @model_validator(mode="before")
    @classmethod
    def _coerce_tradeoff_opt(cls, data: Any) -> Any:
        if isinstance(data, str):
            raw = data.strip()
            return {"id": slug_semantic_id(raw, "opt"), "name": raw[:120]}
        if isinstance(data, dict):
            d = dict(data)
            name = str(d.get("name") or d.get("label") or d.get("title") or "Option").strip()
            d["id"] = slug_semantic_id(str(d.get("id") or name), "opt")
            d["name"] = name[:120]
            d["pros"] = [str(p) for p in maybe_parse_json_list(d.get("pros") or []) if str(p).strip()]
            d["cons"] = [str(c) for c in maybe_parse_json_list(d.get("cons") or []) if str(c).strip()]
            d["cost_tier"] = str(d.get("cost_tier") or d.get("cost") or "")[:80]
            return d
        return data


class QuestionOption(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=140)
    description: str = Field(default="", max_length=240)
    recommended: bool = False

    @model_validator(mode="before")
    @classmethod
    def _coerce_q_opt(cls, data: Any) -> Any:
        if isinstance(data, str):
            raw = data.strip()
            rec = bool(re.search(r"[\(\[]\s*recommended\s*[\)\]]", raw, re.IGNORECASE))
            clean_lbl = re.sub(r"\s*[\(\[]\s*recommended\s*[\)\]]\s*", " ", raw, flags=re.IGNORECASE).strip()
            return {"id": slug_semantic_id(clean_lbl or raw, "opt"), "label": (clean_lbl or raw)[:140], "recommended": rec}
        if isinstance(data, dict):
            d = dict(data)
            raw_lbl = str(d.get("label") or d.get("title") or d.get("text") or d.get("name") or "Option").strip()
            has_tag = bool(re.search(r"[\(\[]\s*recommended\s*[\)\]]", raw_lbl, re.IGNORECASE))
            lbl = re.sub(r"\s*[\(\[]\s*recommended\s*[\)\]]\s*", " ", raw_lbl, flags=re.IGNORECASE).strip() or raw_lbl
            d["id"] = slug_semantic_id(str(d.get("id") or lbl), "opt")
            d["label"] = lbl[:140]
            d["description"] = str(d.get("description") or "")[:240]
            d["recommended"] = bool(d.get("recommended", d.get("is_recommended", False))) or has_tag
            return d
        return data


class DiscoveryQuestion(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    prompt: str = Field(..., min_length=1, max_length=240)
    multi_select: bool = False
    allow_other: bool = True
    other_placeholder: str = Field(default="Something else...", max_length=80)
    options: list[QuestionOption] = Field(default_factory=list)
    board_uuid: str | None = None
    board_title: str | None = None
    message_uuid: str | None = None
    asked_at: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _coerce_question(cls, data: Any) -> Any:
        if isinstance(data, str):
            raw = data.strip()
            return {
                "id": slug_semantic_id(raw, "q"),
                "prompt": raw[:240],
                "multi_select": False,
                "allow_other": True,
                "options": [],
            }
        if isinstance(data, dict):
            d = dict(data)
            prompt = str(d.get("prompt") or d.get("question") or d.get("title") or "").strip()
            d["prompt"] = (prompt or "What should we focus on next?")[:240]
            d["id"] = slug_semantic_id(str(d.get("id") or d["prompt"][:36]), "q")
            if "options" in d:
                d["options"] = maybe_parse_json_list(d["options"]) or []
            d["multi_select"] = bool(d.get("multi_select", d.get("is_multi_select", False)))
            d["allow_other"] = True if d.get("allow_other") is None else bool(d.get("allow_other"))
            if not d.get("other_placeholder"):
                d["other_placeholder"] = "Something else..."
            return d
        return data


class CanvasCard(BaseModel):
    card_id: str
    kind: CardKind
    title: str
    summary: str = ""
    phase: CanvasPhase = "inception"
    status: CardStatus = "proposed"
    chosen_option_id: str | None = None
    message_uuid: str | None = None
    # Analogy fields
    reference_product: str | None = None
    analogy_options: list[AnalogyOption] = Field(default_factory=list)
    # Tradeoff fields
    category: str | None = None
    tradeoff_options: list[TradeoffOption] = Field(default_factory=list)
    # Inspiration fields
    source_library: str | None = None
    url: str | None = None
    why_it_fits: str | None = None
    # Phase transition / Vault ready fields
    target_phase: CanvasPhase | None = None
    highlights: list[str] = Field(default_factory=list)


class CanvasEphemeralAttachment(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    size_bytes: int = 0
    content: str = ""
    image_data_url: str | None = None


class CanvasBootstrapRequest(BaseModel):
    initial_prompt: str = Field(..., min_length=1, max_length=12_000)
    title: str | None = Field(default=None, max_length=120)


class CreateBoardRequest(BaseModel):
    phase: CanvasPhase = "inception"
    title: str = Field(..., min_length=1, max_length=100)
    diagram_kind: DiagramKind = "flowchart"
    session_uuid: str | None = None
    convo_uuid: str | None = None


class BatchBoardSpec(BaseModel):
    phase: CanvasPhase = "inception"
    title: str = Field(..., min_length=1, max_length=100)
    diagram_kind: DiagramKind = "flowchart"


class BatchCreateBoardsRequest(BaseModel):
    template_id: Literal["blank", "product_starter", "system_blueprint"] | None = None
    boards: list[BatchBoardSpec] = Field(default_factory=list, max_length=3)
    session_uuid: str | None = None
    convo_uuid: str | None = None


class DuplicateBoardRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=100)


class CreateCanvasSessionRequest(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    visibility: Literal["shared", "private"] = "shared"
    template_id: Literal["blank", "product_starter", "system_blueprint"] = "blank"
    board_title: str | None = Field(default=None, max_length=100)
    diagram_kind: DiagramKind | None = None
    carry_over_from_convo_uuid: str | None = None


class RenameCanvasSessionRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)


class CreateCanvasThreadRequest(BaseModel):
    session_uuid: str | None = None
    board_uuid: str | None = None
    title: str | None = Field(default=None, max_length=120)
    visibility: Literal["shared", "private"] = "shared"
    carry_over_from_convo_uuid: str | None = None


class SaveBoardRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=100)
    scene_json: dict[str, Any] | None = None
    semantic_index_json: dict[str, Any] | None = None
    memory_summary: str | None = Field(default=None, max_length=2000)
    user_memory_notes: str | None = Field(default=None, max_length=2000)
    expected_revision: int | None = None
    force: bool = False


class CanvasActionRequest(BaseModel):
    action: Literal[
        "switch_phase",
        "switch_board",
        "adopt_card",
        "skip_card",
        "update_feature_status",
        "dismiss_questions",
    ]
    phase: CanvasPhase | None = None
    board_uuid: str | None = None
    session_uuid: str | None = None
    convo_uuid: str | None = None
    card_id: str | None = None
    option_id: str | None = None
    feature_id: str | None = None
    feature_status: FeatureStatus | None = None
    question_ids: list[str] = Field(default_factory=list)


class QuotedCanvasElement(BaseModel):
    """A specific node, frame, or edge selected on the Excalidraw canvas and quoted to the agent."""

    id: str = Field(..., min_length=1, max_length=120)
    label: str = Field(..., min_length=1, max_length=200)
    kind: str = Field(default="node", max_length=40)
    description: str = Field(default="", max_length=320)
    group_label: str = Field(default="", max_length=120)
    neighbors: list[str] = Field(default_factory=list)


class CanvasTurnRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=12_000)
    session_uuid: str | None = None
    convo_uuid: str | None = None
    board_uuid: str | None = None
    phase: CanvasPhase | None = None
    digest: CanvasDigest | None = None
    quoted_elements: list[QuotedCanvasElement] = Field(default_factory=list)
    answered_question_ids: list[str] = Field(default_factory=list)
    freehand_snapshot_data_url: str | None = None
    ephemeral_attachments: list[CanvasEphemeralAttachment] = Field(default_factory=list)
    mode: Literal["managed", "byok"] = "managed"
    model: str | None = None
    effort: Literal["low", "medium", "high"] = "medium"
    web_search: bool = False
    base_url: str | None = None
    search_limits: dict[str, int | None] | None = None


class UpdateGraphNodeRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    summary: str | None = Field(default=None, max_length=2000)
    status: Literal["open", "agreed", "deferred", "rejected", "superseded", "resolved"] | None = None


class CanvasVisualReviewRequest(BaseModel):
    snapshot_data_url: str = Field(..., min_length=32, max_length=4_500_000)
    last_user_prompt: str = Field(default="", max_length=2000)
    mode: Literal["managed", "byok"] = "managed"
    model: str | None = Field(default=None, max_length=200)
    base_url: str | None = Field(default=None, max_length=500)
