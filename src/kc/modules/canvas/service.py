"""Persistence and state management for Interactive Discovery Canvas sessions and boards."""
from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.cache import invalidate_project_cache
from src.kc.core.config import settings
from src.kc.modules.canvas.graph_sync import (
    count_project_graph_nodes,
    sync_canvas_graph_updates,
    sync_card_action_to_graph,
)
from src.kc.modules.canvas.patch_engine import semantic_index_to_mermaid
from src.kc.modules.canvas.schemas import (
    CanvasActionRequest,
    CanvasCard,
    CanvasPhase,
    DiagramKind,
    SaveBoardRequest,
)
from src.kc.modules.canvas.thumbnails import (
    render_board_thumbnail_svg,
    resolve_starter_template,
)
from src.kc.modules.chat.turns import canvas_turn_manager
from src.kc.modules.graph.read_tools import invalidate_allowed_nodes_cache


class CanvasBoardLimitError(RuntimeError):
    """Raised when creating/duplicating a board would exceed session, project, or batch limits."""

    def __init__(
        self,
        *,
        scope: Literal["session", "project", "batch"],
        current_count: int,
        limit: int,
        message: str | None = None,
    ) -> None:
        self.scope = scope
        self.current_count = int(current_count)
        self.limit = int(limit)
        if message:
            msg = message
        elif scope == "batch":
            msg = f"You can create at most {self.limit} boards at once."
        elif scope == "session":
            msg = (
                f"This Canvas session reached the {self.limit}-board limit "
                f"({self.current_count}/{self.limit}). Start a new Canvas session or remove an unused board."
            )
        else:
            msg = (
                f"This workspace reached the {self.limit}-board limit "
                f"({self.current_count}/{self.limit}). Delete an unused board to create a new one."
            )
        super().__init__(msg)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": "BOARD_LIMIT_REACHED",
            "scope": self.scope,
            "current_count": self.current_count,
            "limit": self.limit,
            "message": str(self),
        }

_SAFE_EXCALIDRAW_APP_STATE_KEYS = frozenset(
    {
        "viewBackgroundColor",
        "gridSize",
        "gridStep",
        "gridModeEnabled",
        "scrollX",
        "scrollY",
        "zoom",
    }
)


def _default_scene_json() -> dict[str, Any]:
    return {"elements": [], "appState": {}}


def _sanitize_scene_json(raw: Any) -> dict[str, Any]:
    """Keep elements intact while stripping non-serializable Excalidraw runtime state (e.g. collaborators)."""
    scene = _parse_json_obj(raw, _default_scene_json())
    elements = scene.get("elements")
    if not isinstance(elements, list):
        elements = []
    raw_app_state = scene.get("appState")
    clean_app_state: dict[str, Any] = {}
    if isinstance(raw_app_state, dict):
        for key in _SAFE_EXCALIDRAW_APP_STATE_KEYS:
            if key in raw_app_state and raw_app_state[key] is not None:
                clean_app_state[key] = raw_app_state[key]
    return {"elements": elements, "appState": clean_app_state}


def _default_semantic_index() -> dict[str, Any]:
    return {
        "direction": "LR",
        "frames": [],
        "nodes": [],
        "edges": [],
        "mermaid": "",
    }


def _default_session_state() -> dict[str, Any]:
    return {
        "features": [],
        "cards": [],
        "pending_questions": [],
        "phase_ready": False,
        "vault_ready": False,
    }


def _parse_json_obj(raw: Any, fallback: dict[str, Any]) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            pass
    return dict(fallback)


def _iso_or_none(val: Any) -> str | None:
    if val is None:
        return None
    return val.isoformat() if hasattr(val, "isoformat") else str(val)


def derive_project_title_from_prompt(prompt: str) -> str:
    """Fallback initial project title before the agent names the project via `project_title`."""
    clean = " ".join(re.sub(r"[\r\n\t]+", " ", prompt).split()).strip(" .,:;!?")
    if not clean:
        return "Untitled Discovery"
    words = clean.split()[:4]
    title = " ".join(words).strip(" .,:;!?")
    if len(title) > 64:
        title = title[:61].rstrip() + "..."
    return title[:1].upper() + title[1:] if title else "Untitled Discovery"


def _serialize_board(row: dict[str, Any], *, include_scene: bool = True) -> dict[str, Any]:
    sem = _parse_json_obj(row.get("semantic_index_json"), _default_semantic_index())
    raw_nodes = sem.get("nodes")
    raw_edges = sem.get("edges")
    raw_frames = sem.get("frames")
    nodes: list[Any] = raw_nodes if isinstance(raw_nodes, list) else []
    edges: list[Any] = raw_edges if isinstance(raw_edges, list) else []
    frames: list[Any] = raw_frames if isinstance(raw_frames, list) else []
    raw_scene = row.get("scene_json")
    has_scene = include_scene and raw_scene is not None
    raw_thumb = row.get("thumbnail_svg")
    thumb_svg = (
        str(raw_thumb)
        if isinstance(raw_thumb, str) and raw_thumb.strip().startswith("<svg")
        else render_board_thumbnail_svg(
            sem,
            diagram_kind=str(row.get("diagram_kind") or "flowchart"),
            title=str(row.get("title") or ""),
        )
    )
    return {
        "board_uuid": str(row["board_uuid"]),
        "session_uuid": str(row["session_uuid"]),
        "project_uuid": str(row["project_uuid"]),
        "phase": str(row["phase"]),
        "title": str(row["title"]),
        "diagram_kind": str(row["diagram_kind"]),
        "ordinal": int(row.get("ordinal") or 0),
        "scene_json": _sanitize_scene_json(raw_scene) if has_scene else _default_scene_json(),
        "scene_loaded": has_scene,
        "semantic_index_json": sem,
        "thumbnail_svg": thumb_svg,
        "memory_summary": str(row.get("memory_summary") or "").strip(),
        "user_memory_notes": str(row.get("user_memory_notes") or "").strip(),
        "memory_updated_at": _iso_or_none(row.get("memory_updated_at")),
        "node_count": int(row["node_count"]) if row.get("node_count") is not None else len(nodes),
        "edge_count": int(row["edge_count"]) if row.get("edge_count") is not None else len(edges),
        "frame_count": int(row["frame_count"]) if row.get("frame_count") is not None else len(frames),
        "revision": int(row.get("revision") or 1),
        "created_at": _iso_or_none(row.get("created_at")),
        "updated_at": _iso_or_none(row.get("updated_at")),
    }


def _serialize_thread(r: dict[str, Any], *, primary_convo_uuid: str | None = None) -> dict[str, Any]:
    c_id = str(r["convo_uuid"])
    is_primary = bool(r.get("is_primary")) if "is_primary" in r and r.get("is_primary") is not None else (
        bool(primary_convo_uuid) and c_id == str(primary_convo_uuid)
    )
    return {
        "convo_uuid": c_id,
        "session_uuid": str(r["session_uuid"]),
        "board_uuid": str(r["board_uuid"]) if r.get("board_uuid") else None,
        "board_title": str(r["board_title"]) if r.get("board_title") else None,
        "title": str(r.get("title") or "Canvas Chat"),
        "visibility": str(r.get("visibility") or "shared"),
        "message_count": int(r.get("message_count") or 0),
        "is_primary": is_primary,
        "created_at": _iso_or_none(r.get("created_at")),
        "updated_at": _iso_or_none(r.get("updated_at")),
    }


_QA_ANSWER_LINE_RE = re.compile(r"^-\s*\*\*(.+?)\*\*\s*(?:→|->)\s*(.+)$")


def _norm_question_prompt(raw: str) -> str:
    return re.sub(r"\s+", " ", (raw or "").strip().lower()).rstrip("?.! ")


def merge_open_questions(
    existing: list[Any],
    incoming: list[dict[str, Any]],
    *,
    answered_ids: list[str] | tuple[str, ...] | set[str] = (),
    query_text: str = "",
    board_uuid: str | None = None,
    board_title: str | None = None,
    message_uuid: str | None = None,
    asked_at: str | None = None,
    max_items: int = 25,
) -> list[dict[str, Any]]:
    """Accumulate open questions across turns while removing answered ones and deduplicating."""
    answered_id_set = {str(x).strip() for x in answered_ids if str(x).strip()}
    answered_prompts: set[str] = set()
    for line in (query_text or "").splitlines():
        m = _QA_ANSWER_LINE_RE.match(line.strip())
        if m:
            norm = _norm_question_prompt(m.group(1))
            if norm:
                answered_prompts.add(norm)

    ts = asked_at or datetime.now(UTC).isoformat()
    merged: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_prompts: set[str] = set()

    for raw in existing or []:
        if not isinstance(raw, dict):
            continue
        qid = str(raw.get("id") or "").strip()
        prompt = str(raw.get("prompt") or "").strip()
        norm_p = _norm_question_prompt(prompt)
        if not qid or not prompt:
            continue
        if qid in answered_id_set or (norm_p and norm_p in answered_prompts):
            continue
        if qid in seen_ids or (norm_p and norm_p in seen_prompts):
            continue
        seen_ids.add(qid)
        if norm_p:
            seen_prompts.add(norm_p)
        merged.append(dict(raw))

    for raw in incoming or []:
        if not isinstance(raw, dict):
            continue
        qid = str(raw.get("id") or "").strip()
        prompt = str(raw.get("prompt") or "").strip()
        norm_p = _norm_question_prompt(prompt)
        if not qid or not prompt:
            continue
        if qid in answered_id_set or (norm_p and norm_p in answered_prompts):
            continue
        item = dict(raw)
        if board_uuid and not item.get("board_uuid"):
            item["board_uuid"] = str(board_uuid)
        if board_title and not item.get("board_title"):
            item["board_title"] = str(board_title)
        if message_uuid and not item.get("message_uuid"):
            item["message_uuid"] = str(message_uuid)
        if not item.get("asked_at"):
            item["asked_at"] = ts
        if qid in seen_ids or (norm_p and norm_p in seen_prompts):
            # Replace older copy with fresher options/metadata if re-asked
            merged = [
                item
                if (
                    str(m.get("id") or "") == qid
                    or (norm_p and _norm_question_prompt(str(m.get("prompt") or "")) == norm_p)
                )
                else m
                for m in merged
            ]
            continue
        seen_ids.add(qid)
        if norm_p:
            seen_prompts.add(norm_p)
        merged.append(item)

    if len(merged) > max_items:
        merged = merged[-max_items:]
    return merged


def _serialize_session(
    row: dict[str, Any],
    *,
    project_name: str,
    boards: list[dict[str, Any]],
    messages: list[dict[str, Any]],
    graph_node_count: int,
    doc_count: int = 0,
    project_board_count: int | None = None,
    threads: list[dict[str, Any]] | None = None,
    thread_board_uuid: str | None = None,
) -> dict[str, Any]:
    state = _parse_json_obj(row.get("state_json"), _default_session_state())
    state.setdefault("features", [])
    raw_checkpoints = state.get("turn_checkpoints")
    if isinstance(raw_checkpoints, list):
        state["checkpoint_message_uuids"] = [
            str(cp["human_message_uuid"])
            for cp in raw_checkpoints
            if isinstance(cp, dict) and cp.get("human_message_uuid")
        ]
    else:
        state["checkpoint_message_uuids"] = []
    # Never re-surface deprecated phase_transition ("Ready for System Design") cards.
    raw_cards_val = state.get("cards")
    raw_cards = raw_cards_val if isinstance(raw_cards_val, list) else []
    state["cards"] = [
        c for c in raw_cards if not (isinstance(c, dict) and c.get("kind") == "phase_transition")
    ]
    state.setdefault("phase_ready", False)
    state.setdefault("vault_ready", False)

    session_uuid_str = str(row["session_uuid"])
    project_uuid = str(row["project_uuid"])
    active_handle = (
        canvas_turn_manager.get_active_for_session(session_uuid_str)
        or canvas_turn_manager.get_active_for_project(project_uuid)
    )
    active_turn_id: str | None = active_handle.turn_id if active_handle else None

    # Prevent answered questions and stale open decision cards from reappearing on refresh:
    last_msg = messages[-1] if messages else None
    last_answered_ai = next(
        (m for m in reversed(messages) if m.get("type") == "ai" and m.get("status") == "answered"),
        None,
    )
    last_answered_ai_id = str(last_answered_ai.get("message_uuid") or "") if last_answered_ai else ""
    turn_in_flight_or_answered = (
        active_turn_id is not None
        or (last_msg is not None and last_msg.get("type") == "human")
        or (last_msg is not None and last_msg.get("status") == "streaming")
    )

    # Preserve accumulated open questions across turns until explicitly answered or dismissed.
    pending_qs = state.get("pending_questions")
    if isinstance(pending_qs, list) and pending_qs:
        state["pending_questions"] = [dict(q) for q in pending_qs if isinstance(q, dict) and q.get("prompt")]
    else:
        state["pending_questions"] = []

    # Auto-resolve stale open analogy/tradeoff cards once the user has replied or moved to a newer turn
    cleaned_cards: list[Any] = []
    for c in state["cards"]:
        if isinstance(c, dict) and c.get("kind") in ("analogy", "tradeoff") and c.get("status", "proposed") in ("proposed", "open"):
            c_msg_id = str(c.get("message_uuid") or "")
            if turn_in_flight_or_answered or (c_msg_id and last_answered_ai_id and c_msg_id != last_answered_ai_id):
                c = {**c, "status": "skipped"}
        cleaned_cards.append(c)
    state["cards"] = cleaned_cards

    compacted_at_iso = _iso_or_none(row.get("compacted_at"))
    compacted_wm_iso = _iso_or_none(row.get("compacted_through_created_at"))
    raw_summary = row.get("convo_summary") if "convo_summary" in row else row.get("summary")
    summary_str = str(raw_summary).strip() if raw_summary and str(raw_summary).strip() else None
    compacted_count = int(row.get("compacted_message_count") or 0)
    raw_total_count = row.get("total_message_count")
    total_msg_count = int(raw_total_count) if raw_total_count is not None else len(messages)
    max_msgs = int(settings.chat_max_messages_per_conversation)
    convo_title = str(row.get("convo_title") or "").strip() or f"Discovery Canvas — {project_name}"
    session_title = (
        str(state.get("session_title") or "").strip()
        or str(row.get("session_title") or "").strip()
        or convo_title
    )
    proj_board_cnt = int(project_board_count) if project_board_count is not None else len(boards)
    resolved_convo_uuid = str(row.get("active_convo_uuid") or row["convo_uuid"])
    resolved_thread_board = (
        str(thread_board_uuid)
        if thread_board_uuid
        else (str(row["thread_board_uuid"]) if row.get("thread_board_uuid") else None)
    )
    resolved_threads = list(threads) if threads is not None else [
        {
            "convo_uuid": resolved_convo_uuid,
            "session_uuid": session_uuid_str,
            "board_uuid": resolved_thread_board,
            "board_title": None,
            "title": convo_title,
            "visibility": str(row.get("convo_visibility") or "shared"),
            "message_count": total_msg_count,
            "is_primary": True,
            "created_at": _iso_or_none(row.get("created_at")),
            "updated_at": _iso_or_none(row.get("updated_at")),
        }
    ]

    return {
        "session_uuid": session_uuid_str,
        "project_uuid": project_uuid,
        "project_name": project_name,
        "convo_uuid": resolved_convo_uuid,
        "session_title": session_title,
        "conversation_title": convo_title,
        "thread_board_uuid": resolved_thread_board,
        "threads": resolved_threads,
        "phase": str(row["phase"]),
        "active_board_uuid": str(row["active_board_uuid"]) if row.get("active_board_uuid") else None,
        "active_turn_id": active_turn_id,
        "state": state,
        "boards": boards,
        "board_limits": {
            "session_count": len(boards),
            "max_per_session": int(settings.canvas_max_boards_per_session),
            "project_count": proj_board_cnt,
            "max_per_project": int(settings.canvas_max_boards_per_project),
            "max_batch": int(settings.canvas_max_batch_create_boards),
        },
        "messages": messages,
        "window": {
            "summary": summary_str,
            "compacted_through_created_at": compacted_wm_iso,
            "compacted_message_count": compacted_count,
            "compacted_at": compacted_at_iso,
            "message_count": total_msg_count,
            "max_messages": max_msgs,
            "window_full": total_msg_count >= max_msgs,
        },
        "graph_node_count": graph_node_count,
        "doc_count": int(doc_count),
        "created_at": _iso_or_none(row.get("created_at")),
        "updated_at": _iso_or_none(row.get("updated_at")),
    }


async def _assert_board_limits(
    session: AsyncSession,
    *,
    project_uuid: str,
    session_uuid: str | None,
    adding: int = 1,
) -> tuple[int, int]:
    """Validate batch, per-session, and per-project board caps before inserting boards."""
    max_batch = int(settings.canvas_max_batch_create_boards)
    if adding > max_batch:
        raise CanvasBoardLimitError(scope="batch", current_count=adding, limit=max_batch)

    counts = (
        await session.execute(
            text(
                """
                SELECT
                    count(*) FILTER (WHERE session_uuid = CAST(:s AS uuid)) AS session_count,
                    count(*) AS project_count
                FROM canvas_boards
                WHERE project_uuid = CAST(:p AS uuid)
                """
            ),
            {"p": str(project_uuid), "s": str(session_uuid) if session_uuid else None},
        )
    ).mappings().first()
    sess_cnt = int(counts.get("session_count") or 0) if counts else 0
    proj_cnt = int(counts.get("project_count") or 0) if counts else 0

    max_sess = int(settings.canvas_max_boards_per_session)
    if session_uuid and (sess_cnt + adding) > max_sess:
        raise CanvasBoardLimitError(scope="session", current_count=sess_cnt, limit=max_sess)

    max_proj = int(settings.canvas_max_boards_per_project)
    if (proj_cnt + adding) > max_proj:
        raise CanvasBoardLimitError(scope="project", current_count=proj_cnt, limit=max_proj)

    return sess_cnt, proj_cnt


async def _load_boards(session: AsyncSession, session_uuid: str) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                """
                SELECT board_uuid, session_uuid, project_uuid, phase, title, diagram_kind,
                       ordinal, scene_json, semantic_index_json, thumbnail_svg,
                       memory_summary, user_memory_notes, memory_updated_at, revision, created_at, updated_at
                FROM canvas_boards
                WHERE session_uuid = :s
                ORDER BY phase ASC, ordinal ASC, created_at ASC
                """
            ),
            {"s": str(session_uuid)},
        )
    ).mappings().all()
    return [_serialize_board(dict(r)) for r in rows]


async def _insert_board(
    session: AsyncSession,
    *,
    session_uuid: str,
    project_uuid: str,
    phase: CanvasPhase,
    title: str,
    diagram_kind: DiagramKind,
    ordinal: int,
    semantic_index: dict[str, Any] | None = None,
    scene_json: dict[str, Any] | None = None,
    memory_summary: str = "",
    user_memory_notes: str = "",
) -> dict[str, Any]:
    board_uuid = str(uuid.uuid4())
    sem = dict(semantic_index or _default_semantic_index())
    if sem.get("nodes") and not sem.get("mermaid"):
        sem["mermaid"] = semantic_index_to_mermaid(sem)
    clean_title = title.strip()[:100]
    clean_memory = (memory_summary or "").strip()[:2000]
    clean_user_mem = (user_memory_notes or "").strip()[:2000]
    thumb = render_board_thumbnail_svg(sem, diagram_kind=diagram_kind, title=clean_title)
    clean_scene = _sanitize_scene_json(scene_json) if scene_json is not None else _default_scene_json()
    row = (
        await session.execute(
            text(
                """
                INSERT INTO canvas_boards (
                    board_uuid, session_uuid, project_uuid, phase, title, diagram_kind,
                    ordinal, scene_json, semantic_index_json, thumbnail_svg,
                    memory_summary, user_memory_notes, memory_updated_at, revision
                )
                VALUES (
                    :b, :s, :p, :phase, :title, :kind,
                    :ord, CAST(:scene AS jsonb), CAST(:sem AS jsonb), :thumb,
                    :mem, :user_mem, CASE WHEN :mem <> '' OR :user_mem <> '' THEN now() ELSE NULL END, 1
                )
                RETURNING board_uuid, session_uuid, project_uuid, phase, title, diagram_kind,
                          ordinal, scene_json, semantic_index_json, thumbnail_svg,
                          memory_summary, user_memory_notes, memory_updated_at, revision, created_at, updated_at
                """
            ),
            {
                "b": board_uuid,
                "s": str(session_uuid),
                "p": str(project_uuid),
                "phase": phase,
                "title": clean_title,
                "kind": diagram_kind,
                "ord": ordinal,
                "scene": json.dumps(clean_scene),
                "sem": json.dumps(sem),
                "thumb": thumb,
                "mem": clean_memory,
                "user_mem": clean_user_mem,
            },
        )
    ).mappings().one()
    return _serialize_board(dict(row))


async def _create_canvas_session_with_default_board(
    session: AsyncSession,
    *,
    project_uuid: str,
    project_name: str,
    user_uuid: str,
    title: str | None = None,
    visibility: Literal["shared", "private"] = "shared",
    template_id: str | None = None,
    board_title: str | None = None,
    diagram_kind: DiagramKind | None = None,
    existing_convo_uuid: str | None = None,
    initial_summary: str | None = None,
    compacted_message_count: int = 0,
    commit: bool = True,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Insert a `kind='canvas'` conversation (or attach existing), `canvas_sessions`, and 1-3 starter boards."""
    starter_specs = [
        dict(spec)
        for spec in resolve_starter_template(template_id)[: int(settings.canvas_max_batch_create_boards)]
    ]
    if starter_specs:
        if board_title and board_title.strip():
            starter_specs[0]["title"] = board_title.strip()[:100]
        if diagram_kind is not None:
            starter_specs[0]["diagram_kind"] = diagram_kind
            if diagram_kind in ("architecture", "deployment") and template_id in (None, "blank"):
                starter_specs[0]["phase"] = "system_design"
    await _assert_board_limits(
        session,
        project_uuid=project_uuid,
        session_uuid=None,
        adding=len(starter_specs),
    )

    convo_title = (title or "").strip()[:120] or f"Discovery Canvas — {project_name}"[:120]
    if existing_convo_uuid:
        convo_uuid = str(existing_convo_uuid)
        await session.execute(
            text("UPDATE conversations SET kind = 'canvas', updated_at = now() WHERE convo_uuid = :c"),
            {"c": convo_uuid},
        )
    else:
        convo_uuid = str(uuid.uuid4())
        clean_summary = initial_summary.strip() if initial_summary and initial_summary.strip() else None
        if clean_summary is not None:
            await session.execute(
                text(
                    """
                    INSERT INTO conversations (
                        convo_uuid, project_uuid, created_by, title, visibility, kind,
                        summary, compacted_message_count, compacted_at
                    )
                    VALUES (:c, :p, :u, :t, :v, 'canvas', :sum, :cnt, now())
                    """
                ),
                {
                    "c": convo_uuid,
                    "p": project_uuid,
                    "u": str(user_uuid),
                    "t": convo_title,
                    "v": visibility,
                    "sum": clean_summary,
                    "cnt": max(0, int(compacted_message_count)),
                },
            )
        else:
            await session.execute(
                text(
                    """
                    INSERT INTO conversations (convo_uuid, project_uuid, created_by, title, visibility, kind)
                    VALUES (:c, :p, :u, :t, :v, 'canvas')
                    """
                ),
                {
                    "c": convo_uuid,
                    "p": project_uuid,
                    "u": str(user_uuid),
                    "t": convo_title,
                    "v": visibility,
                },
            )

    initial_phase: CanvasPhase = (
        "system_design"
        if starter_specs and starter_specs[0].get("phase") == "system_design"
        else "inception"
    )
    session_uuid = str(uuid.uuid4())
    init_state = _default_session_state()
    init_state["session_title"] = convo_title
    sess_row = (
        await session.execute(
            text(
                """
                INSERT INTO canvas_sessions (
                    session_uuid, project_uuid, convo_uuid, phase, state_json, created_by
                )
                VALUES (:s, :p, :c, :phase, CAST(:st AS jsonb), :u)
                RETURNING session_uuid, project_uuid, convo_uuid, phase, active_board_uuid,
                          state_json, created_at, updated_at
                """
            ),
            {
                "s": session_uuid,
                "p": project_uuid,
                "c": convo_uuid,
                "phase": initial_phase,
                "st": json.dumps(init_state),
                "u": str(user_uuid),
            },
        )
    ).mappings().one()

    created_boards: list[dict[str, Any]] = []
    phase_ordinals: dict[str, int] = {}
    for spec in starter_specs:
        b_phase: CanvasPhase = "system_design" if spec.get("phase") == "system_design" else "inception"
        b_kind: DiagramKind = spec.get("diagram_kind", "flowchart")
        ord_val = phase_ordinals.get(b_phase, 0)
        phase_ordinals[b_phase] = ord_val + 1
        created_boards.append(
            await _insert_board(
                session,
                session_uuid=session_uuid,
                project_uuid=project_uuid,
                phase=b_phase,
                title=str(spec.get("title") or "User Journey"),
                diagram_kind=b_kind,
                ordinal=ord_val,
            )
        )

    first_board_uuid = created_boards[0]["board_uuid"]
    await session.execute(
        text("UPDATE canvas_sessions SET active_board_uuid = :b WHERE session_uuid = :s"),
        {"b": first_board_uuid, "s": session_uuid},
    )
    await session.execute(
        text(
            """
            UPDATE conversations
            SET canvas_session_uuid = CAST(:s AS uuid), updated_at = now()
            WHERE convo_uuid = CAST(:c AS uuid)
            """
        ),
        {"s": session_uuid, "c": convo_uuid},
    )
    if commit:
        await session.commit()

    sess_dict = dict(sess_row)
    sess_dict["active_board_uuid"] = first_board_uuid
    sess_dict["convo_title"] = convo_title
    sess_dict["convo_visibility"] = visibility
    if initial_summary and initial_summary.strip():
        sess_dict["convo_summary"] = initial_summary.strip()
        sess_dict["compacted_message_count"] = max(0, int(compacted_message_count))
    return sess_dict, created_boards


async def bootstrap_canvas_project(
    session: AsyncSession,
    *,
    user_uuid: str,
    initial_prompt: str,
    title: str | None = None,
) -> dict[str, Any]:
    """Create a brand-new Project + owner membership + Conversation + Canvas Session + default board."""
    clean_prompt = initial_prompt.strip()
    if not clean_prompt:
        raise ValueError("Initial prompt must not be empty")
    project_name = (title or "").strip() or derive_project_title_from_prompt(clean_prompt)

    created_proj = (
        await session.execute(
            text(
                """
                INSERT INTO projects (name, description, created_by)
                VALUES (:n, :d, :u)
                RETURNING project_uuid, name
                """
            ),
            {"n": project_name, "d": clean_prompt[:400], "u": str(user_uuid)},
        )
    ).mappings().one()
    project_uuid = str(created_proj["project_uuid"])

    await session.execute(
        text(
            """
            INSERT INTO project_members (project_uuid, user_uuid, role)
            VALUES (:p, :u, 'owner')
            """
        ),
        {"p": project_uuid, "u": str(user_uuid)},
    )

    sess_dict, boards = await _create_canvas_session_with_default_board(
        session,
        project_uuid=project_uuid,
        project_name=project_name,
        user_uuid=user_uuid,
    )
    return _serialize_session(
        sess_dict,
        project_name=project_name,
        boards=boards,
        messages=[],
        graph_node_count=0,
        project_board_count=len(boards),
    )


def _serialize_message(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "message_uuid": str(r["message_uuid"]),
        "convo_uuid": str(r["convo_uuid"]),
        "user_uuid": str(r["user_uuid"]) if r.get("user_uuid") else None,
        "content": str(r.get("content") or ""),
        "type": str(r["type"]),
        "status": str(r["status"]),
        "mode": str(r.get("mode") or "managed"),
        "model": str(r.get("model") or ""),
        "input_tokens": int(r.get("input_tokens") or 0),
        "output_tokens": int(r.get("output_tokens") or 0),
        "error": r.get("error"),
        "created_at": _iso_or_none(r.get("created_at")),
    }


async def list_canvas_sessions(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
) -> list[dict[str, Any]]:
    """List all Canvas sessions visible to `user_uuid` in `project_uuid`, newest first."""
    rows = (
        await session.execute(
            text(
                """
                SELECT
                    cs.session_uuid,
                    cs.project_uuid,
                    cs.convo_uuid,
                    cs.phase,
                    cs.active_board_uuid,
                    COALESCE(NULLIF(BTRIM(cs.state_json->>'session_title'), ''), c.title) AS title,
                    c.visibility,
                    (SELECT count(*) FROM canvas_boards b WHERE b.session_uuid = cs.session_uuid) AS board_count,
                    (
                        SELECT count(*)
                        FROM conversations ct
                        WHERE (ct.canvas_session_uuid = cs.session_uuid OR ct.convo_uuid = cs.convo_uuid)
                          AND ct.deleted_at IS NULL
                          AND (ct.visibility = 'shared' OR ct.created_by = CAST(:u AS uuid))
                    ) AS thread_count,
                    (SELECT count(*) FROM messages m WHERE m.convo_uuid = cs.convo_uuid) AS message_count,
                    cs.created_at,
                    cs.updated_at
                FROM canvas_sessions cs
                JOIN conversations c ON c.convo_uuid = cs.convo_uuid
                WHERE cs.project_uuid = CAST(:p AS uuid)
                  AND c.deleted_at IS NULL
                  AND (c.visibility = 'shared' OR c.created_by = CAST(:u AS uuid))
                ORDER BY cs.updated_at DESC, cs.created_at DESC
                """
            ),
            {"p": str(project_uuid), "u": str(user_uuid)},
        )
    ).mappings().all()

    return [
        {
            "session_uuid": str(r["session_uuid"]),
            "project_uuid": str(r["project_uuid"]),
            "convo_uuid": str(r["convo_uuid"]),
            "title": str(r.get("title") or "Discovery Canvas"),
            "visibility": str(r.get("visibility") or "shared"),
            "phase": str(r.get("phase") or "inception"),
            "active_board_uuid": str(r["active_board_uuid"]) if r.get("active_board_uuid") else None,
            "board_count": int(r.get("board_count") or 0),
            "thread_count": max(1, int(r.get("thread_count") or 1)),
            "message_count": int(r.get("message_count") or 0),
            "created_at": _iso_or_none(r.get("created_at")),
            "updated_at": _iso_or_none(r.get("updated_at")),
        }
        for r in rows
    ]


async def rename_canvas_session(
    session: AsyncSession,
    *,
    project_uuid: str,
    session_uuid: str,
    user_uuid: str,
    title: str,
) -> dict[str, Any]:
    """Rename a Canvas session independently of its chat threads (stored in `state_json.session_title`)."""
    clean_title = (title or "").strip()[:120]
    if not clean_title:
        raise ValueError("Canvas title cannot be empty")
    p_str = str(project_uuid)
    s_str = str(session_uuid)
    row = (
        await session.execute(
            text(
                """
                SELECT cs.session_uuid, c.visibility, c.created_by
                FROM canvas_sessions cs
                JOIN conversations c ON c.convo_uuid = cs.convo_uuid
                WHERE cs.project_uuid = CAST(:p AS uuid)
                  AND cs.session_uuid = CAST(:s AS uuid)
                  AND c.deleted_at IS NULL
                """
            ),
            {"p": p_str, "s": s_str},
        )
    ).mappings().first()
    if row is None:
        raise LookupError("Canvas session not found")
    if row["visibility"] == "private" and str(row["created_by"]) != str(user_uuid):
        raise PermissionError("Private canvas session belongs to another user")

    updated = (
        await session.execute(
            text(
                """
                UPDATE canvas_sessions
                SET state_json = jsonb_set(
                        COALESCE(state_json, '{}'::jsonb),
                        '{session_title}',
                        to_jsonb(CAST(:t AS text)),
                        true
                    ),
                    updated_at = now()
                WHERE project_uuid = CAST(:p AS uuid)
                  AND session_uuid = CAST(:s AS uuid)
                RETURNING session_uuid, project_uuid, updated_at
                """
            ),
            {"p": p_str, "s": s_str, "t": clean_title},
        )
    ).mappings().one()
    await session.commit()
    return {
        "session_uuid": str(updated["session_uuid"]),
        "project_uuid": str(updated["project_uuid"]),
        "title": clean_title,
        "updated_at": _iso_or_none(updated.get("updated_at")),
    }


async def list_all_canvas_conversations(
    session: AsyncSession,
    *,
    user_uuid: str,
    project_uuid: str | None = None,
    session_uuid: str | None = None,
    search: str | None = None,
    limit: int = 250,
) -> dict[str, Any]:
    """List every visible Canvas chat conversation across all Canvas sessions (and optionally all projects)."""
    clean_search = (search or "").strip()
    search_like = f"%{clean_search}%" if clean_search else None
    clamped_limit = max(1, min(int(limit or 250), 500))

    rows = (
        await session.execute(
            text(
                """
                SELECT
                    c.convo_uuid,
                    c.project_uuid,
                    p.name AS project_name,
                    pm.role AS project_role,
                    cs.session_uuid,
                    cs.convo_uuid AS primary_convo_uuid,
                    COALESCE(
                        NULLIF(BTRIM(cs.state_json->>'session_title'), ''),
                        cp.title,
                        c.title
                    ) AS session_title,
                    c.board_uuid,
                    cb.title AS board_title,
                    cb.diagram_kind AS board_diagram_kind,
                    (SELECT count(*) FROM canvas_boards b_cnt WHERE b_cnt.session_uuid = cs.session_uuid) AS board_count,
                    c.title,
                    c.visibility,
                    (c.convo_uuid = cs.convo_uuid) AS is_primary,
                    (SELECT count(*) FROM messages m_cnt WHERE m_cnt.convo_uuid = c.convo_uuid) AS message_count,
                    EXISTS (
                        SELECT 1 FROM messages m_act
                        WHERE m_act.convo_uuid = c.convo_uuid
                          AND m_act.type = 'ai'
                          AND m_act.status IN ('pending', 'streaming')
                    ) AS has_active_turn,
                    (
                        SELECT LEFT(REGEXP_REPLACE(COALESCE(m_last.content, ''), E'\\s+', ' ', 'g'), 160)
                        FROM messages m_last
                        WHERE m_last.convo_uuid = c.convo_uuid
                          AND m_last.content IS NOT NULL
                          AND BTRIM(m_last.content) <> ''
                        ORDER BY m_last.created_at DESC
                        LIMIT 1
                    ) AS last_message_preview,
                    c.created_at,
                    c.updated_at
                FROM conversations c
                JOIN projects p ON p.project_uuid = c.project_uuid
                JOIN project_members pm ON pm.project_uuid = p.project_uuid AND pm.user_uuid = CAST(:u AS uuid)
                JOIN canvas_sessions cs
                    ON cs.session_uuid = c.canvas_session_uuid
                    OR cs.convo_uuid = c.convo_uuid
                LEFT JOIN conversations cp ON cp.convo_uuid = cs.convo_uuid
                LEFT JOIN canvas_boards cb ON cb.board_uuid = c.board_uuid
                WHERE p.deleted_at IS NULL
                  AND c.deleted_at IS NULL
                  AND COALESCE(c.kind, 'normal') = 'canvas'
                  AND (c.visibility = 'shared' OR c.created_by = CAST(:u AS uuid))
                  AND EXISTS (SELECT 1 FROM messages m_any WHERE m_any.convo_uuid = c.convo_uuid)
                  AND (CAST(:p AS uuid) IS NULL OR c.project_uuid = CAST(:p AS uuid))
                  AND (CAST(:s AS uuid) IS NULL OR cs.session_uuid = CAST(:s AS uuid))
                  AND (
                      CAST(:q AS text) IS NULL
                      OR c.title ILIKE CAST(:q AS text)
                      OR p.name ILIKE CAST(:q AS text)
                      OR COALESCE(NULLIF(BTRIM(cs.state_json->>'session_title'), ''), cp.title, '') ILIKE CAST(:q AS text)
                      OR COALESCE(cb.title, '') ILIKE CAST(:q AS text)
                  )
                ORDER BY c.updated_at DESC, c.created_at DESC
                LIMIT :lim
                """
            ),
            {
                "u": str(user_uuid),
                "p": str(project_uuid) if project_uuid else None,
                "s": str(session_uuid) if session_uuid else None,
                "q": search_like,
                "lim": clamped_limit,
            },
        )
    ).mappings().all()

    conversations_out: list[dict[str, Any]] = []
    sessions_map: dict[str, dict[str, Any]] = {}
    for r in rows:
        sess_id = str(r["session_uuid"])
        proj_id = str(r["project_uuid"])
        proj_name = str(r.get("project_name") or "Workspace")
        sess_title = str(r.get("session_title") or f"Discovery Canvas — {proj_name}")
        msg_cnt = int(r.get("message_count") or 0)
        upd = _iso_or_none(r.get("updated_at"))
        item = {
            "convo_uuid": str(r["convo_uuid"]),
            "project_uuid": proj_id,
            "project_name": proj_name,
            "project_role": str(r.get("project_role") or "view"),
            "session_uuid": sess_id,
            "session_title": sess_title,
            "board_uuid": str(r["board_uuid"]) if r.get("board_uuid") else None,
            "board_title": str(r["board_title"]) if r.get("board_title") else None,
            "board_diagram_kind": str(r["board_diagram_kind"]) if r.get("board_diagram_kind") else None,
            "board_count": int(r.get("board_count") or 0),
            "title": str(r.get("title") or "Canvas Chat"),
            "visibility": str(r.get("visibility") or "shared"),
            "is_primary": bool(r.get("is_primary")),
            "message_count": msg_cnt,
            "has_active_turn": bool(r.get("has_active_turn")),
            "last_message_preview": str(r.get("last_message_preview") or "").strip() or None,
            "created_at": _iso_or_none(r.get("created_at")),
            "updated_at": upd,
        }
        conversations_out.append(item)

        if sess_id not in sessions_map:
            sessions_map[sess_id] = {
                "session_uuid": sess_id,
                "project_uuid": proj_id,
                "project_name": proj_name,
                "project_role": item["project_role"],
                "primary_convo_uuid": str(r["primary_convo_uuid"]),
                "title": sess_title,
                "board_count": item["board_count"],
                "thread_count": 0,
                "message_count": 0,
                "updated_at": upd,
            }
        sessions_map[sess_id]["thread_count"] += 1
        sessions_map[sess_id]["message_count"] += msg_cnt

    return {
        "conversations": conversations_out,
        "sessions": list(sessions_map.values()),
        "total": len(conversations_out),
    }


async def create_canvas_session(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    title: str | None = None,
    visibility: Literal["shared", "private"] = "shared",
    template_id: str | None = None,
    board_title: str | None = None,
    diagram_kind: DiagramKind | None = None,
    existing_convo_uuid: str | None = None,
    initial_summary: str | None = None,
    compacted_message_count: int = 0,
    commit: bool = True,
) -> dict[str, Any]:
    """Create a new Canvas session + `kind='canvas'` conversation + 1-3 starter boards in `project_uuid`."""
    p_str = str(project_uuid)
    proj_row = (
        await session.execute(
            text(
                """
                SELECT
                    p.name AS project_name,
                    (SELECT count(*) FROM nodes n WHERE n.project_uuid = p.project_uuid) AS graph_node_count,
                    (SELECT count(*) FROM documents d WHERE d.project_uuid = p.project_uuid AND d.status = 'ready' AND d.deleted_at IS NULL) AS doc_count,
                    (SELECT count(*) FROM canvas_boards cb WHERE cb.project_uuid = p.project_uuid) AS project_board_count
                FROM projects p
                WHERE p.project_uuid = CAST(:p AS uuid) AND p.deleted_at IS NULL
                """
            ),
            {"p": p_str},
        )
    ).mappings().first()
    if proj_row is None:
        raise LookupError("Project not found")

    project_name = str(proj_row["project_name"])
    sess_dict, boards = await _create_canvas_session_with_default_board(
        session,
        project_uuid=p_str,
        project_name=project_name,
        user_uuid=user_uuid,
        title=title,
        visibility=visibility,
        template_id=template_id,
        board_title=board_title,
        diagram_kind=diagram_kind,
        existing_convo_uuid=existing_convo_uuid,
        initial_summary=initial_summary,
        compacted_message_count=compacted_message_count,
        commit=commit,
    )
    return _serialize_session(
        sess_dict,
        project_name=project_name,
        boards=boards,
        messages=[],
        graph_node_count=int(proj_row.get("graph_node_count") or 0),
        doc_count=int(proj_row.get("doc_count") or 0),
        project_board_count=int(proj_row.get("project_board_count") or 0) + len(boards),
    )


async def _load_session_threads(
    session: AsyncSession,
    *,
    session_uuid: str,
    primary_convo_uuid: str,
    user_uuid: str,
    board_uuid: str | None = None,
) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                """
                SELECT
                    c.convo_uuid,
                    CAST(:s AS uuid) AS session_uuid,
                    c.board_uuid,
                    b.title AS board_title,
                    c.title,
                    c.visibility,
                    (c.convo_uuid = CAST(:primary_c AS uuid)) AS is_primary,
                    (SELECT count(*) FROM messages m WHERE m.convo_uuid = c.convo_uuid) AS message_count,
                    c.created_at,
                    c.updated_at
                FROM conversations c
                LEFT JOIN canvas_boards b ON b.board_uuid = c.board_uuid
                WHERE c.deleted_at IS NULL
                  AND (c.canvas_session_uuid = CAST(:s AS uuid) OR c.convo_uuid = CAST(:primary_c AS uuid))
                  AND (c.visibility = 'shared' OR c.created_by = CAST(:u AS uuid))
                  AND (CAST(:b AS uuid) IS NULL OR c.board_uuid = CAST(:b AS uuid))
                  AND (
                      c.convo_uuid = CAST(:primary_c AS uuid)
                      OR EXISTS (SELECT 1 FROM messages m_any WHERE m_any.convo_uuid = c.convo_uuid)
                  )
                ORDER BY c.updated_at DESC, c.created_at DESC
                """
            ),
            {
                "s": str(session_uuid),
                "primary_c": str(primary_convo_uuid),
                "u": str(user_uuid),
                "b": str(board_uuid) if board_uuid else None,
            },
        )
    ).mappings().all()
    return [_serialize_thread(dict(r), primary_convo_uuid=primary_convo_uuid) for r in rows]


async def list_canvas_threads(
    session: AsyncSession,
    *,
    project_uuid: str,
    session_uuid: str,
    user_uuid: str,
    board_uuid: str | None = None,
) -> list[dict[str, Any]]:
    """List visible chat threads attached to a canvas session (optionally filtered to one board)."""
    sess_row = (
        await session.execute(
            text(
                """
                SELECT session_uuid, convo_uuid
                FROM canvas_sessions
                WHERE project_uuid = CAST(:p AS uuid) AND session_uuid = CAST(:s AS uuid)
                """
            ),
            {"p": str(project_uuid), "s": str(session_uuid)},
        )
    ).mappings().first()
    if sess_row is None:
        raise LookupError("Canvas session not found")
    return await _load_session_threads(
        session,
        session_uuid=str(sess_row["session_uuid"]),
        primary_convo_uuid=str(sess_row["convo_uuid"]),
        user_uuid=str(user_uuid),
        board_uuid=board_uuid,
    )


async def create_canvas_thread(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    session_uuid: str | None = None,
    board_uuid: str | None = None,
    title: str | None = None,
    visibility: Literal["shared", "private"] = "shared",
    initial_summary: str | None = None,
    compacted_message_count: int = 0,
    commit: bool = True,
    lightweight: bool = False,
) -> dict[str, Any]:
    """Create a fresh chat thread inside an existing Canvas session (optionally pinned to one board).

    When `lightweight=True` on a live `AsyncSession`, collapses validation/counting and insert/update
    into 2 DB round-trips and returns a compact thread descriptor without re-downloading all board
    scenes and session state.
    """
    p_str = str(project_uuid)
    resolved_session_uuid = str(session_uuid) if session_uuid else None
    resolved_board_uuid = str(board_uuid) if board_uuid else None
    board_title: str | None = None
    board_phase: CanvasPhase | None = None

    if lightweight and isinstance(session, AsyncSession):
        meta_row = (
            await session.execute(
                text(
                    """
                    WITH target_board AS (
                        SELECT board_uuid, session_uuid, title, phase
                        FROM canvas_boards
                        WHERE CAST(:b AS uuid) IS NOT NULL
                          AND project_uuid = CAST(:p AS uuid)
                          AND board_uuid = CAST(:b AS uuid)
                        LIMIT 1
                    ),
                    target_session AS (
                        SELECT cs.session_uuid, cs.convo_uuid, cs.phase, cs.active_board_uuid
                        FROM canvas_sessions cs
                        JOIN conversations c ON c.convo_uuid = cs.convo_uuid
                        WHERE cs.project_uuid = CAST(:p AS uuid)
                          AND c.deleted_at IS NULL
                          AND (c.visibility = 'shared' OR c.created_by = CAST(:u AS uuid))
                          AND (
                              COALESCE(CAST(:s AS uuid), (SELECT session_uuid FROM target_board)) IS NULL
                              OR cs.session_uuid = COALESCE(CAST(:s AS uuid), (SELECT session_uuid FROM target_board))
                          )
                        ORDER BY cs.updated_at DESC, cs.created_at DESC
                        LIMIT 1
                    )
                    SELECT
                        ts.session_uuid,
                        ts.convo_uuid AS primary_convo_uuid,
                        ts.phase AS session_phase,
                        ts.active_board_uuid,
                        tb.board_uuid AS matched_board_uuid,
                        tb.session_uuid AS board_session_uuid,
                        tb.title AS board_title,
                        tb.phase AS board_phase,
                        (
                            SELECT count(*)
                            FROM conversations ct
                            WHERE ct.deleted_at IS NULL
                              AND (ct.canvas_session_uuid = ts.session_uuid OR ct.convo_uuid = ts.convo_uuid)
                              AND (ct.visibility = 'shared' OR ct.created_by = CAST(:u AS uuid))
                              AND (
                                  CAST(:b AS uuid) IS NULL
                                  OR ct.board_uuid = CAST(:b AS uuid)
                                  OR (ct.board_uuid IS NULL AND ct.convo_uuid = ts.convo_uuid)
                              )
                        ) AS existing_thread_count
                    FROM target_session ts
                    LEFT JOIN target_board tb ON TRUE
                    """
                ),
                {"p": p_str, "u": str(user_uuid), "s": resolved_session_uuid, "b": resolved_board_uuid},
            )
        ).mappings().first()
        if meta_row is None:
            raise LookupError("Canvas session not found")
        if resolved_board_uuid:
            if not meta_row.get("matched_board_uuid"):
                raise LookupError("Canvas board not found")
            if str(meta_row["board_session_uuid"]) != str(meta_row["session_uuid"]):
                raise ValueError("Board does not belong to the specified canvas session")
            board_title = str(meta_row["board_title"])
            board_phase = "system_design" if str(meta_row["board_phase"]) == "system_design" else "inception"

        resolved_session_uuid = str(meta_row["session_uuid"])
        effective_phase: CanvasPhase = (
            board_phase
            if board_phase is not None
            else ("system_design" if str(meta_row["session_phase"]) == "system_design" else "inception")
        )
        effective_active_board = (
            resolved_board_uuid
            if resolved_board_uuid
            else (str(meta_row["active_board_uuid"]) if meta_row.get("active_board_uuid") else None)
        )
        clean_title = (title or "").strip()[:120]
        if not clean_title:
            next_num = int(meta_row.get("existing_thread_count") or 0) + 1
            clean_title = (
                f"{board_title} — Chat {next_num}"[:120]
                if board_title
                else f"Canvas Chat {next_num}"[:120]
            )

        new_convo_uuid = str(uuid.uuid4())
        clean_summary = initial_summary.strip() if initial_summary and initial_summary.strip() else None
        write_row = (
            await session.execute(
                text(
                    """
                    WITH ins AS (
                        INSERT INTO conversations (
                            convo_uuid, project_uuid, created_by, title, visibility, kind,
                            canvas_session_uuid, board_uuid, summary, compacted_message_count, compacted_at
                        )
                        VALUES (
                            CAST(:c AS uuid), CAST(:p AS uuid), CAST(:u AS uuid), :t, :v, 'canvas',
                            CAST(:s AS uuid), CAST(:b AS uuid), :sum, :cnt,
                            CASE WHEN CAST(:sum AS text) IS NOT NULL THEN now() ELSE NULL END
                        )
                        RETURNING created_at, updated_at, compacted_at
                    ),
                    upd AS (
                        UPDATE canvas_sessions
                        SET active_board_uuid = COALESCE(CAST(:b AS uuid), active_board_uuid),
                            phase = :phase,
                            updated_at = now()
                        WHERE session_uuid = CAST(:s AS uuid)
                        RETURNING session_uuid
                    )
                    SELECT ins.created_at, ins.updated_at, ins.compacted_at
                    FROM ins
                    """
                ),
                {
                    "c": new_convo_uuid,
                    "p": p_str,
                    "u": str(user_uuid),
                    "t": clean_title,
                    "v": visibility,
                    "s": resolved_session_uuid,
                    "b": resolved_board_uuid,
                    "sum": clean_summary,
                    "cnt": max(0, int(compacted_message_count)) if clean_summary is not None else 0,
                    "phase": effective_phase,
                },
            )
        ).mappings().one()
        if commit:
            await session.commit()

        def _fmt_ts(val: Any) -> str | None:
            if val is None:
                return None
            return val.isoformat() if hasattr(val, "isoformat") else str(val)

        created_iso = _fmt_ts(write_row.get("created_at"))
        updated_iso = _fmt_ts(write_row.get("updated_at"))
        compacted_iso = _fmt_ts(write_row.get("compacted_at"))
        return {
            "lightweight": True,
            "session_uuid": resolved_session_uuid,
            "project_uuid": p_str,
            "convo_uuid": new_convo_uuid,
            "conversation_title": clean_title,
            "thread_board_uuid": resolved_board_uuid,
            "active_board_uuid": effective_active_board,
            "phase": effective_phase,
            "thread": {
                "convo_uuid": new_convo_uuid,
                "session_uuid": resolved_session_uuid,
                "board_uuid": resolved_board_uuid,
                "board_title": board_title,
                "title": clean_title,
                "visibility": visibility,
                "is_primary": False,
                "message_count": 0,
                "created_at": created_iso,
                "updated_at": updated_iso,
            },
            "window": {
                "summary": clean_summary,
                "compacted_message_count": max(0, int(compacted_message_count)) if clean_summary is not None else 0,
                "compacted_at": compacted_iso,
                "message_count": 0,
                "max_messages": settings.chat_max_messages_per_conversation,
                "window_full": False,
            },
        }

    if resolved_board_uuid:
        b_row = (
            await session.execute(
                text(
                    """
                    SELECT board_uuid, session_uuid, title, phase
                    FROM canvas_boards
                    WHERE project_uuid = CAST(:p AS uuid)
                      AND board_uuid = CAST(:b AS uuid)
                    """
                ),
                {"p": p_str, "b": resolved_board_uuid},
            )
        ).mappings().first()
        if b_row is None:
            raise LookupError("Canvas board not found")
        if resolved_session_uuid and str(b_row["session_uuid"]) != resolved_session_uuid:
            raise ValueError("Board does not belong to the specified canvas session")
        resolved_session_uuid = str(b_row["session_uuid"])
        board_title = str(b_row["title"])
        board_phase = "system_design" if str(b_row["phase"]) == "system_design" else "inception"

    if resolved_session_uuid:
        sess_row = (
            await session.execute(
                text(
                    """
                    SELECT cs.session_uuid, cs.convo_uuid
                    FROM canvas_sessions cs
                    JOIN conversations c ON c.convo_uuid = cs.convo_uuid
                    WHERE cs.project_uuid = CAST(:p AS uuid)
                      AND cs.session_uuid = CAST(:s AS uuid)
                      AND c.deleted_at IS NULL
                      AND (c.visibility = 'shared' OR c.created_by = CAST(:u AS uuid))
                    """
                ),
                {"p": p_str, "s": resolved_session_uuid, "u": str(user_uuid)},
            )
        ).mappings().first()
        if sess_row is None:
            raise LookupError("Canvas session not found")
    else:
        sess_row = (
            await session.execute(
                text(
                    """
                    SELECT cs.session_uuid, cs.convo_uuid
                    FROM canvas_sessions cs
                    JOIN conversations c ON c.convo_uuid = cs.convo_uuid
                    WHERE cs.project_uuid = CAST(:p AS uuid)
                      AND c.deleted_at IS NULL
                      AND (c.visibility = 'shared' OR c.created_by = CAST(:u AS uuid))
                    ORDER BY cs.updated_at DESC, cs.created_at DESC
                    LIMIT 1
                    """
                ),
                {"p": p_str, "u": str(user_uuid)},
            )
        ).mappings().first()
        if sess_row is None:
            raise LookupError("Canvas session not found")
        resolved_session_uuid = str(sess_row["session_uuid"])

    existing_threads = await _load_session_threads(
        session,
        session_uuid=resolved_session_uuid,
        primary_convo_uuid=str(sess_row["convo_uuid"]),
        user_uuid=str(user_uuid),
        board_uuid=resolved_board_uuid,
    )
    clean_title = (title or "").strip()[:120]
    if not clean_title:
        next_num = len(existing_threads) + 1
        if board_title:
            clean_title = f"{board_title} — Chat {next_num}"[:120]
        else:
            clean_title = f"Canvas Chat {next_num}"[:120]

    new_convo_uuid = str(uuid.uuid4())
    clean_summary = initial_summary.strip() if initial_summary and initial_summary.strip() else None
    if clean_summary is not None:
        await session.execute(
            text(
                """
                INSERT INTO conversations (
                    convo_uuid, project_uuid, created_by, title, visibility, kind,
                    canvas_session_uuid, board_uuid, summary, compacted_message_count, compacted_at
                )
                VALUES (
                    CAST(:c AS uuid), CAST(:p AS uuid), CAST(:u AS uuid), :t, :v, 'canvas',
                    CAST(:s AS uuid), CAST(:b AS uuid), :sum, :cnt, now()
                )
                """
            ),
            {
                "c": new_convo_uuid,
                "p": p_str,
                "u": str(user_uuid),
                "t": clean_title,
                "v": visibility,
                "s": resolved_session_uuid,
                "b": resolved_board_uuid,
                "sum": clean_summary,
                "cnt": max(0, int(compacted_message_count)),
            },
        )
    else:
        await session.execute(
            text(
                """
                INSERT INTO conversations (
                    convo_uuid, project_uuid, created_by, title, visibility, kind,
                    canvas_session_uuid, board_uuid
                )
                VALUES (
                    CAST(:c AS uuid), CAST(:p AS uuid), CAST(:u AS uuid), :t, :v, 'canvas',
                    CAST(:s AS uuid), CAST(:b AS uuid)
                )
                """
            ),
            {
                "c": new_convo_uuid,
                "p": p_str,
                "u": str(user_uuid),
                "t": clean_title,
                "v": visibility,
                "s": resolved_session_uuid,
                "b": resolved_board_uuid,
            },
        )

    if resolved_board_uuid and board_phase:
        await session.execute(
            text(
                """
                UPDATE canvas_sessions
                SET active_board_uuid = CAST(:b AS uuid), phase = :phase, updated_at = now()
                WHERE session_uuid = CAST(:s AS uuid)
                """
            ),
            {"b": resolved_board_uuid, "phase": board_phase, "s": resolved_session_uuid},
        )
    else:
        await session.execute(
            text("UPDATE canvas_sessions SET updated_at = now() WHERE session_uuid = CAST(:s AS uuid)"),
            {"s": resolved_session_uuid},
        )

    if commit:
        await session.commit()

    return await get_or_create_canvas_session(
        session,
        project_uuid=p_str,
        user_uuid=str(user_uuid),
        session_uuid=resolved_session_uuid,
        convo_uuid=new_convo_uuid,
        include_all_scenes=False,
    )


async def delete_canvas_thread(
    session: AsyncSession,
    *,
    project_uuid: str,
    convo_uuid: str,
    user_uuid: str,
) -> dict[str, Any]:
    """Soft-delete a canvas chat thread while preserving at least one thread on the session."""
    p_str = str(project_uuid)
    c_str = str(convo_uuid)
    row = (
        await session.execute(
            text(
                """
                SELECT
                    c.convo_uuid,
                    c.visibility,
                    c.created_by,
                    COALESCE(c.canvas_session_uuid, cs.session_uuid) AS session_uuid,
                    cs_primary.convo_uuid AS primary_convo_uuid
                FROM conversations c
                LEFT JOIN canvas_sessions cs ON cs.convo_uuid = c.convo_uuid
                LEFT JOIN canvas_sessions cs_primary
                    ON cs_primary.session_uuid = COALESCE(c.canvas_session_uuid, cs.session_uuid)
                WHERE c.convo_uuid = CAST(:c AS uuid)
                  AND c.project_uuid = CAST(:p AS uuid)
                  AND c.deleted_at IS NULL
                """
            ),
            {"c": c_str, "p": p_str},
        )
    ).mappings().first()
    if row is None or row.get("session_uuid") is None:
        raise LookupError("Canvas thread not found")
    if row["visibility"] == "private" and str(row["created_by"]) != str(user_uuid):
        raise PermissionError("Private conversation belongs to another user")

    sess_uuid = str(row["session_uuid"])
    primary_c = str(row["primary_convo_uuid"])
    all_threads = await _load_session_threads(
        session,
        session_uuid=sess_uuid,
        primary_convo_uuid=primary_c,
        user_uuid=str(user_uuid),
    )
    remaining = [t for t in all_threads if t["convo_uuid"] != c_str]
    if not remaining:
        raise ValueError("Cannot delete the only remaining chat thread in a canvas session")

    next_convo_uuid = remaining[0]["convo_uuid"]
    await session.execute(
        text("UPDATE conversations SET deleted_at = now(), updated_at = now() WHERE convo_uuid = CAST(:c AS uuid)"),
        {"c": c_str},
    )
    if primary_c == c_str:
        await session.execute(
            text(
                """
                UPDATE canvas_sessions
                SET convo_uuid = CAST(:next_c AS uuid), updated_at = now()
                WHERE session_uuid = CAST(:s AS uuid)
                """
            ),
            {"next_c": next_convo_uuid, "s": sess_uuid},
        )
    await session.commit()
    return {
        "deleted": True,
        "convo_uuid": c_str,
        "session_uuid": sess_uuid,
        "next_convo_uuid": next_convo_uuid,
    }


async def get_or_create_canvas_session(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    convo_uuid: str | None = None,
    session_uuid: str | None = None,
    include_all_scenes: bool = True,
) -> dict[str, Any]:
    """Load an existing canvas session for `project_uuid` (optionally scoped by `session_uuid` or `convo_uuid`),
    or initialize one automatically if none exists yet."""
    p_str = str(project_uuid)
    s_filter = str(session_uuid) if session_uuid else None
    c_filter = str(convo_uuid) if convo_uuid else None
    bundle = (
        await session.execute(
            text(
                """
                SELECT
                    p.name AS project_name,
                    cs.session_uuid,
                    cs.project_uuid,
                    cs.convo_uuid,
                    COALESCE(c.convo_uuid, cs.convo_uuid) AS active_convo_uuid,
                    c.board_uuid AS thread_board_uuid,
                    c.visibility AS convo_visibility,
                    cs.phase,
                    cs.active_board_uuid,
                    cs.state_json,
                    cs.created_at,
                    cs.updated_at,
                    COALESCE(
                        NULLIF(BTRIM(cs.state_json->>'session_title'), ''),
                        (SELECT cp.title FROM conversations cp WHERE cp.convo_uuid = cs.convo_uuid LIMIT 1),
                        c.title
                    ) AS session_title,
                    c.title AS convo_title,
                    c.summary AS convo_summary,
                    c.compacted_through_created_at,
                    c.compacted_message_count,
                    c.compacted_at,
                    (SELECT count(*) FROM messages m_tot WHERE m_tot.convo_uuid = COALESCE(c.convo_uuid, cs.convo_uuid)) AS total_message_count,
                    (SELECT count(*) FROM nodes n WHERE n.project_uuid = p.project_uuid) AS graph_node_count,
                    (SELECT count(*) FROM documents d WHERE d.project_uuid = p.project_uuid AND d.status = 'ready' AND d.deleted_at IS NULL) AS doc_count,
                    (SELECT count(*) FROM canvas_boards cb_all WHERE cb_all.project_uuid = p.project_uuid) AS project_board_count,
                    coalesce(
                        (
                            SELECT jsonb_agg(
                                jsonb_build_object(
                                    'board_uuid', b.board_uuid,
                                    'session_uuid', b.session_uuid,
                                    'project_uuid', b.project_uuid,
                                    'phase', b.phase,
                                    'title', b.title,
                                    'diagram_kind', b.diagram_kind,
                                    'ordinal', b.ordinal,
                                    'scene_json', CASE
                                        WHEN :all_scenes OR b.board_uuid = COALESCE(c.board_uuid, cs.active_board_uuid) THEN b.scene_json
                                        ELSE NULL
                                    END,
                                    'semantic_index_json', b.semantic_index_json,
                                    'thumbnail_svg', b.thumbnail_svg,
                                    'memory_summary', b.memory_summary,
                                    'user_memory_notes', b.user_memory_notes,
                                    'memory_updated_at', b.memory_updated_at,
                                    'revision', b.revision,
                                    'created_at', b.created_at,
                                    'updated_at', b.updated_at
                                )
                                ORDER BY b.phase ASC, b.ordinal ASC, b.created_at ASC
                            )
                            FROM canvas_boards b
                            WHERE b.session_uuid = cs.session_uuid
                        ),
                        '[]'::jsonb
                    ) AS boards_json,
                    coalesce(
                        (
                            SELECT jsonb_agg(
                                jsonb_build_object(
                                    'convo_uuid', ct.convo_uuid,
                                    'session_uuid', cs.session_uuid,
                                    'board_uuid', ct.board_uuid,
                                    'board_title', cb_t.title,
                                    'title', ct.title,
                                    'visibility', ct.visibility,
                                    'is_primary', (ct.convo_uuid = cs.convo_uuid),
                                    'message_count', (SELECT count(*) FROM messages m_t WHERE m_t.convo_uuid = ct.convo_uuid),
                                    'created_at', ct.created_at,
                                    'updated_at', ct.updated_at
                                )
                                ORDER BY ct.updated_at DESC, ct.created_at DESC
                            )
                            FROM conversations ct
                            LEFT JOIN canvas_boards cb_t ON cb_t.board_uuid = ct.board_uuid
                            WHERE ct.deleted_at IS NULL
                              AND (ct.canvas_session_uuid = cs.session_uuid OR ct.convo_uuid = cs.convo_uuid)
                              AND (ct.visibility = 'shared' OR ct.created_by = CAST(:u AS uuid))
                              AND (
                                  ct.convo_uuid = COALESCE(c.convo_uuid, cs.convo_uuid)
                                  OR EXISTS (SELECT 1 FROM messages m_any WHERE m_any.convo_uuid = ct.convo_uuid)
                              )
                        ),
                        '[]'::jsonb
                    ) AS threads_json,
                    coalesce(
                        (
                            SELECT jsonb_agg(
                                jsonb_build_object(
                                    'message_uuid', m.message_uuid,
                                    'convo_uuid', m.convo_uuid,
                                    'user_uuid', m.user_uuid,
                                    'content', m.content,
                                    'type', m.type,
                                    'status', m.status,
                                    'mode', m.mode,
                                    'model', m.model,
                                    'input_tokens', m.input_tokens,
                                    'output_tokens', m.output_tokens,
                                    'error', m.error,
                                    'created_at', m.created_at
                                )
                                ORDER BY m.created_at ASC
                            )
                            FROM (
                                SELECT message_uuid, convo_uuid, user_uuid, content, type, status, mode, model,
                                       input_tokens, output_tokens, error, created_at
                                FROM messages
                                WHERE convo_uuid = COALESCE(c.convo_uuid, cs.convo_uuid)
                                ORDER BY created_at DESC
                                LIMIT 100
                            ) m
                        ),
                        '[]'::jsonb
                    ) AS messages_json
                FROM projects p
                LEFT JOIN LATERAL (
                    SELECT cs_in.*
                    FROM canvas_sessions cs_in
                    JOIN conversations c_in ON c_in.convo_uuid = cs_in.convo_uuid
                    WHERE cs_in.project_uuid = p.project_uuid
                      AND c_in.deleted_at IS NULL
                      AND (c_in.visibility = 'shared' OR c_in.created_by = CAST(:u AS uuid))
                      AND (CAST(:s_id AS uuid) IS NULL OR cs_in.session_uuid = CAST(:s_id AS uuid))
                      AND (
                          CAST(:c_id AS uuid) IS NULL
                          OR cs_in.convo_uuid = CAST(:c_id AS uuid)
                          OR EXISTS (
                              SELECT 1
                              FROM conversations c_t
                              WHERE c_t.convo_uuid = CAST(:c_id AS uuid)
                                AND c_t.canvas_session_uuid = cs_in.session_uuid
                                AND c_t.deleted_at IS NULL
                                AND (c_t.visibility = 'shared' OR c_t.created_by = CAST(:u AS uuid))
                          )
                      )
                    ORDER BY cs_in.updated_at DESC, cs_in.created_at DESC
                    LIMIT 1
                ) cs ON TRUE
                LEFT JOIN LATERAL (
                    SELECT c_act.*
                    FROM conversations c_act
                    WHERE cs.session_uuid IS NOT NULL
                      AND c_act.deleted_at IS NULL
                      AND (c_act.visibility = 'shared' OR c_act.created_by = CAST(:u AS uuid))
                      AND (
                          (
                              CAST(:c_id AS uuid) IS NOT NULL
                              AND c_act.convo_uuid = CAST(:c_id AS uuid)
                              AND (c_act.canvas_session_uuid = cs.session_uuid OR c_act.convo_uuid = cs.convo_uuid)
                          )
                          OR (CAST(:c_id AS uuid) IS NULL AND c_act.convo_uuid = cs.convo_uuid)
                      )
                    LIMIT 1
                ) c ON TRUE
                WHERE p.project_uuid = :p AND p.deleted_at IS NULL
                """
            ),
            {
                "p": p_str,
                "u": str(user_uuid),
                "s_id": s_filter,
                "c_id": c_filter,
                "all_scenes": bool(include_all_scenes),
            },
        )
    ).mappings().first()

    if bundle is None:
        raise LookupError("Project not found")

    project_name = str(bundle["project_name"])
    node_count = int(bundle.get("graph_node_count") or 0)
    doc_count = int(bundle.get("doc_count") or 0)
    proj_board_count = int(bundle.get("project_board_count") or 0)

    threads: list[dict[str, Any]] | None = None
    if bundle.get("session_uuid") is None:
        if s_filter is not None:
            raise LookupError("Canvas session not found")
        if c_filter is not None:
            c_row = (
                await session.execute(
                    text(
                        """
                        SELECT convo_uuid, title, visibility, created_by
                        FROM conversations
                        WHERE convo_uuid = CAST(:c AS uuid)
                          AND project_uuid = CAST(:p AS uuid)
                          AND deleted_at IS NULL
                        """
                    ),
                    {"c": c_filter, "p": p_str},
                )
            ).mappings().first()
            if c_row is None:
                raise LookupError("Canvas conversation not found")
            if c_row["visibility"] == "private" and str(c_row["created_by"]) != str(user_uuid):
                raise PermissionError("Private conversation belongs to another user")
            sess_dict, boards = await _create_canvas_session_with_default_board(
                session,
                project_uuid=p_str,
                project_name=project_name,
                user_uuid=user_uuid,
                title=str(c_row.get("title") or "") or None,
                existing_convo_uuid=c_filter,
            )
            messages: list[dict[str, Any]] = []
            proj_board_count += len(boards)
        else:
            sess_dict, boards = await _create_canvas_session_with_default_board(
                session,
                project_uuid=p_str,
                project_name=project_name,
                user_uuid=user_uuid,
            )
            messages = []
            proj_board_count += len(boards)
    else:
        sess_dict = dict(bundle)
        raw_boards = bundle.get("boards_json") or []
        if isinstance(raw_boards, str):
            raw_boards = json.loads(raw_boards)
        thread_board = str(sess_dict["thread_board_uuid"]) if sess_dict.get("thread_board_uuid") else None
        active_b_id = (
            thread_board
            if (c_filter and thread_board and any(str(r.get("board_uuid") or "") == thread_board for r in raw_boards))
            else (str(sess_dict["active_board_uuid"]) if sess_dict.get("active_board_uuid") else None)
        )
        if active_b_id:
            sess_dict["active_board_uuid"] = active_b_id
            matched_b = next((r for r in raw_boards if str(r.get("board_uuid") or "") == active_b_id), None)
            if matched_b and matched_b.get("phase"):
                sess_dict["phase"] = str(matched_b["phase"])
        boards = [
            _serialize_board(
                dict(r),
                include_scene=bool(include_all_scenes or str(r.get("board_uuid") or "") == active_b_id),
            )
            for r in raw_boards
        ]
        if not boards:
            board = await _insert_board(
                session,
                session_uuid=str(sess_dict["session_uuid"]),
                project_uuid=p_str,
                phase="inception",
                title="User Journey",
                diagram_kind="flowchart",
                ordinal=0,
            )
            boards = [board]
            proj_board_count += 1
            await session.execute(
                text("UPDATE canvas_sessions SET active_board_uuid = :b WHERE session_uuid = :s"),
                {"b": board["board_uuid"], "s": str(sess_dict["session_uuid"])},
            )
            await session.commit()
            sess_dict["active_board_uuid"] = board["board_uuid"]
        raw_messages = bundle.get("messages_json") or []
        if isinstance(raw_messages, str):
            raw_messages = json.loads(raw_messages)
        messages = [_serialize_message(dict(r)) for r in raw_messages]
        raw_threads = bundle.get("threads_json") or []
        if isinstance(raw_threads, str):
            raw_threads = json.loads(raw_threads)
        primary_convo = str(sess_dict.get("convo_uuid") or "")
        threads = [_serialize_thread(dict(t), primary_convo_uuid=primary_convo) for t in raw_threads]

    return _serialize_session(
        sess_dict,
        project_name=project_name,
        boards=boards,
        messages=messages,
        graph_node_count=node_count,
        doc_count=doc_count,
        project_board_count=proj_board_count,
        threads=threads,
    )


async def get_board_detail(
    session: AsyncSession,
    *,
    project_uuid: str,
    board_uuid: str,
) -> dict[str, Any]:
    """Fetch a single board with its full `scene_json` + `semantic_index_json` (for on-demand lazy hydration)."""
    row = (
        await session.execute(
            text(
                """
                SELECT board_uuid, session_uuid, project_uuid, phase, title, diagram_kind,
                       ordinal, scene_json, semantic_index_json, thumbnail_svg,
                       memory_summary, user_memory_notes, memory_updated_at, revision, created_at, updated_at
                FROM canvas_boards
                WHERE project_uuid = CAST(:p AS uuid) AND board_uuid = CAST(:b AS uuid)
                """
            ),
            {"p": str(project_uuid), "b": str(board_uuid)},
        )
    ).mappings().first()
    if row is None:
        raise LookupError("Canvas board not found")
    return _serialize_board(dict(row), include_scene=True)


async def create_board(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    phase: CanvasPhase,
    title: str,
    diagram_kind: DiagramKind,
    session_uuid: str | None = None,
    convo_uuid: str | None = None,
) -> dict[str, Any]:
    sess = await get_or_create_canvas_session(
        session,
        project_uuid=project_uuid,
        user_uuid=user_uuid,
        session_uuid=session_uuid,
        convo_uuid=convo_uuid,
        include_all_scenes=False,
    )
    await _assert_board_limits(
        session,
        project_uuid=str(project_uuid),
        session_uuid=sess["session_uuid"],
        adding=1,
    )
    same_phase = [b for b in sess["boards"] if b["phase"] == phase]
    board = await _insert_board(
        session,
        session_uuid=sess["session_uuid"],
        project_uuid=str(project_uuid),
        phase=phase,
        title=title,
        diagram_kind=diagram_kind,
        ordinal=len(same_phase),
    )
    await session.execute(
        text(
            """
            UPDATE canvas_sessions
            SET active_board_uuid = :b, phase = :phase, updated_at = now()
            WHERE session_uuid = :s
            """
        ),
        {"b": board["board_uuid"], "phase": phase, "s": sess["session_uuid"]},
    )
    await session.commit()
    return board


async def create_boards_batch(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    boards_spec: list[dict[str, Any]],
    session_uuid: str | None = None,
    convo_uuid: str | None = None,
) -> dict[str, Any]:
    """Create 1..N (up to `canvas_max_batch_create_boards`) boards at once in a Canvas session."""
    if not boards_spec:
        raise ValueError("Provide at least one board or a starter template")
    sess = await get_or_create_canvas_session(
        session,
        project_uuid=project_uuid,
        user_uuid=user_uuid,
        session_uuid=session_uuid,
        convo_uuid=convo_uuid,
        include_all_scenes=False,
    )
    await _assert_board_limits(
        session,
        project_uuid=str(project_uuid),
        session_uuid=sess["session_uuid"],
        adding=len(boards_spec),
    )
    phase_ordinals: dict[str, int] = {}
    for existing_b in sess["boards"]:
        p = str(existing_b.get("phase") or "inception")
        phase_ordinals[p] = phase_ordinals.get(p, 0) + 1

    created: list[dict[str, Any]] = []
    for spec in boards_spec:
        b_phase: CanvasPhase = "system_design" if spec.get("phase") == "system_design" else "inception"
        b_kind: DiagramKind = spec.get("diagram_kind", "flowchart")
        ord_val = phase_ordinals.get(b_phase, 0)
        phase_ordinals[b_phase] = ord_val + 1
        created.append(
            await _insert_board(
                session,
                session_uuid=sess["session_uuid"],
                project_uuid=str(project_uuid),
                phase=b_phase,
                title=str(spec.get("title") or "Untitled Board"),
                diagram_kind=b_kind,
                ordinal=ord_val,
            )
        )

    first = created[0]
    await session.execute(
        text(
            """
            UPDATE canvas_sessions
            SET active_board_uuid = :b, phase = :phase, updated_at = now()
            WHERE session_uuid = :s
            """
        ),
        {"b": first["board_uuid"], "phase": first["phase"], "s": sess["session_uuid"]},
    )
    await session.commit()
    return {
        "session_uuid": sess["session_uuid"],
        "convo_uuid": sess["convo_uuid"],
        "active_board_uuid": first["board_uuid"],
        "boards": created,
    }


async def duplicate_board(
    session: AsyncSession,
    *,
    project_uuid: str,
    board_uuid: str,
    user_uuid: str,
    new_title: str | None = None,
) -> dict[str, Any]:
    """Duplicate an existing Canvas board within its session (respecting board limits)."""
    _ = user_uuid
    existing = (
        await session.execute(
            text(
                """
                SELECT board_uuid, session_uuid, project_uuid, phase, title, diagram_kind,
                       ordinal, scene_json, semantic_index_json, thumbnail_svg, memory_summary, user_memory_notes
                FROM canvas_boards
                WHERE project_uuid = CAST(:p AS uuid) AND board_uuid = CAST(:b AS uuid)
                """
            ),
            {"p": str(project_uuid), "b": str(board_uuid)},
        )
    ).mappings().first()
    if existing is None:
        raise LookupError("Canvas board not found")

    sess_id = str(existing["session_uuid"])
    await _assert_board_limits(
        session,
        project_uuid=str(project_uuid),
        session_uuid=sess_id,
        adding=1,
    )
    ord_row = (
        await session.execute(
            text(
                """
                SELECT COALESCE(MAX(ordinal), -1) + 1 AS next_ord
                FROM canvas_boards
                WHERE session_uuid = CAST(:s AS uuid) AND phase = :phase
                """
            ),
            {"s": sess_id, "phase": existing["phase"]},
        )
    ).mappings().first()
    next_ord = int(ord_row["next_ord"]) if ord_row and ord_row.get("next_ord") is not None else 0
    copy_title = (new_title or "").strip()[:100] or f"{str(existing['title'])[:88]} (Copy)"
    sem = _parse_json_obj(existing.get("semantic_index_json"), _default_semantic_index())
    scene = _sanitize_scene_json(existing.get("scene_json"))
    dup = await _insert_board(
        session,
        session_uuid=sess_id,
        project_uuid=str(project_uuid),
        phase=existing["phase"],
        title=copy_title,
        diagram_kind=existing["diagram_kind"],
        ordinal=next_ord,
        semantic_index=sem,
        scene_json=scene,
        memory_summary=str(existing.get("memory_summary") or ""),
        user_memory_notes=str(existing.get("user_memory_notes") or ""),
    )
    await session.execute(
        text("UPDATE canvas_sessions SET updated_at = now() WHERE session_uuid = CAST(:s AS uuid)"),
        {"s": sess_id},
    )
    await session.commit()
    return dup


async def list_boards_dashboard(
    session: AsyncSession,
    *,
    user_uuid: str,
    project_uuid: str | None = None,
    session_uuid: str | None = None,
    diagram_kind: str | None = None,
    search: str | None = None,
    sort: Literal["updated_desc", "created_desc", "title_asc"] = "updated_desc",
    limit: int = 120,
) -> dict[str, Any]:
    """Canva-style lightweight Boards Dashboard query (omits heavy `scene_json`, includes SVG thumbnails)."""
    order_clause = {
        "updated_desc": "b.updated_at DESC, b.created_at DESC",
        "created_desc": "b.created_at DESC",
        "title_asc": "LOWER(b.title) ASC, b.updated_at DESC",
    }.get(sort, "b.updated_at DESC, b.created_at DESC")

    clean_search = (search or "").strip()
    search_like = f"%{clean_search}%" if clean_search else None
    clean_kind = (
        diagram_kind
        if diagram_kind in ("flowchart", "dfd", "uml", "architecture", "deployment", "freeform")
        else None
    )
    clamped_limit = max(1, min(int(limit or 120), 250))

    rows = (
        await session.execute(
            text(
                f"""
                SELECT
                    b.board_uuid,
                    b.session_uuid,
                    b.project_uuid,
                    p.name AS project_name,
                    cs.convo_uuid,
                    COALESCE(NULLIF(BTRIM(cs.state_json->>'session_title'), ''), c.title) AS conversation_title,
                    COALESCE(NULLIF(BTRIM(cs.state_json->>'session_title'), ''), c.title) AS session_title,
                    pm.role AS project_role,
                    b.phase,
                    b.title,
                    b.diagram_kind,
                    b.ordinal,
                    b.revision,
                    b.thumbnail_svg,
                    CASE WHEN b.thumbnail_svg IS NULL THEN b.semantic_index_json ELSE NULL END AS fallback_sem,
                    COALESCE(jsonb_array_length(b.semantic_index_json->'nodes'), 0) AS node_count,
                    COALESCE(jsonb_array_length(b.semantic_index_json->'edges'), 0) AS edge_count,
                    COALESCE(jsonb_array_length(b.semantic_index_json->'frames'), 0) AS frame_count,
                    (
                        SELECT count(*)
                        FROM conversations ct
                        WHERE ct.deleted_at IS NULL
                          AND (ct.visibility = 'shared' OR ct.created_by = CAST(:u AS uuid))
                          AND (
                              ct.board_uuid = b.board_uuid
                              OR (ct.canvas_session_uuid = b.session_uuid AND ct.board_uuid IS NULL)
                              OR ct.convo_uuid = cs.convo_uuid
                          )
                    ) AS thread_count,
                    b.created_at,
                    b.updated_at
                FROM canvas_boards b
                JOIN canvas_sessions cs ON cs.session_uuid = b.session_uuid
                JOIN conversations c ON c.convo_uuid = cs.convo_uuid
                JOIN projects p ON p.project_uuid = b.project_uuid
                JOIN project_members pm ON pm.project_uuid = p.project_uuid AND pm.user_uuid = CAST(:u AS uuid)
                WHERE p.deleted_at IS NULL
                  AND c.deleted_at IS NULL
                  AND (c.visibility = 'shared' OR c.created_by = CAST(:u AS uuid))
                  AND (CAST(:p AS uuid) IS NULL OR b.project_uuid = CAST(:p AS uuid))
                  AND (CAST(:s AS uuid) IS NULL OR b.session_uuid = CAST(:s AS uuid))
                  AND (CAST(:kind AS text) IS NULL OR b.diagram_kind = CAST(:kind AS text))
                  AND (
                      CAST(:q AS text) IS NULL
                      OR b.title ILIKE CAST(:q AS text)
                      OR p.name ILIKE CAST(:q AS text)
                      OR c.title ILIKE CAST(:q AS text)
                      OR COALESCE(cs.state_json->>'session_title', '') ILIKE CAST(:q AS text)
                      OR b.semantic_index_json::text ILIKE CAST(:q AS text)
                  )
                ORDER BY {order_clause}
                LIMIT :lim
                """
            ),
            {
                "u": str(user_uuid),
                "p": str(project_uuid) if project_uuid else None,
                "s": str(session_uuid) if session_uuid else None,
                "kind": clean_kind,
                "q": search_like,
                "lim": clamped_limit,
            },
        )
    ).mappings().all()

    items: list[dict[str, Any]] = []
    for r in rows:
        raw_thumb = r.get("thumbnail_svg")
        if isinstance(raw_thumb, str) and raw_thumb.strip().startswith("<svg"):
            thumb = raw_thumb
        else:
            fallback_sem = _parse_json_obj(r.get("fallback_sem"), _default_semantic_index())
            thumb = render_board_thumbnail_svg(
                fallback_sem,
                diagram_kind=str(r.get("diagram_kind") or "flowchart"),
                title=str(r.get("title") or ""),
            )
        items.append(
            {
                "board_uuid": str(r["board_uuid"]),
                "session_uuid": str(r["session_uuid"]),
                "project_uuid": str(r["project_uuid"]),
                "project_name": str(r.get("project_name") or "Workspace"),
                "convo_uuid": str(r["convo_uuid"]),
                "conversation_title": str(r.get("conversation_title") or "Discovery Canvas"),
                "session_title": str(r.get("session_title") or r.get("conversation_title") or "Discovery Canvas"),
                "project_role": str(r.get("project_role") or "view"),
                "phase": str(r["phase"]),
                "title": str(r["title"]),
                "diagram_kind": str(r["diagram_kind"]),
                "ordinal": int(r.get("ordinal") or 0),
                "revision": int(r.get("revision") or 1),
                "node_count": int(r.get("node_count") or 0),
                "edge_count": int(r.get("edge_count") or 0),
                "frame_count": int(r.get("frame_count") or 0),
                "thread_count": max(1, int(r.get("thread_count") or 1)),
                "thumbnail_svg": thumb,
                "created_at": _iso_or_none(r.get("created_at")),
                "updated_at": _iso_or_none(r.get("updated_at")),
            }
        )

    return {
        "boards": items,
        "total": len(items),
        "limits": {
            "max_per_session": int(settings.canvas_max_boards_per_session),
            "max_per_project": int(settings.canvas_max_boards_per_project),
            "max_batch": int(settings.canvas_max_batch_create_boards),
        },
    }


async def save_board_scene(
    session: AsyncSession,
    *,
    project_uuid: str,
    board_uuid: str,
    body: SaveBoardRequest,
) -> dict[str, Any]:
    existing = (
        await session.execute(
            text(
                """
                SELECT board_uuid, session_uuid, project_uuid, phase, title, diagram_kind,
                       ordinal, scene_json, semantic_index_json, memory_summary, user_memory_notes,
                       memory_updated_at, revision, created_at, updated_at
                FROM canvas_boards
                WHERE project_uuid = :p AND board_uuid = :b
                """
            ),
            {"p": str(project_uuid), "b": str(board_uuid)},
        )
    ).mappings().first()
    if existing is None:
        raise LookupError("Canvas board not found")

    current_rev = int(existing["revision"])
    if body.expected_revision is not None and not body.force and body.expected_revision != current_rev:
        raise CanvasRevisionConflictError(
            f"Board revision conflict: expected {body.expected_revision}, current is {current_rev}"
        )

    next_title = body.title.strip()[:100] if body.title is not None else str(existing["title"])
    next_scene = (
        _sanitize_scene_json(body.scene_json)
        if body.scene_json is not None
        else _sanitize_scene_json(existing["scene_json"])
    )
    next_sem = (
        dict(body.semantic_index_json)
        if body.semantic_index_json is not None
        else _parse_json_obj(existing["semantic_index_json"], _default_semantic_index())
    )
    memory_changed = body.memory_summary is not None or body.user_memory_notes is not None
    next_memory = (
        body.memory_summary.strip()[:2000]
        if body.memory_summary is not None
        else str(existing.get("memory_summary") or "")
    )
    next_user_memory = (
        body.user_memory_notes.strip()[:2000]
        if body.user_memory_notes is not None
        else str(existing.get("user_memory_notes") or "")
    )
    if next_sem.get("nodes"):
        next_sem["mermaid"] = semantic_index_to_mermaid(next_sem)
    elif "mermaid" not in next_sem:
        next_sem["mermaid"] = ""
    next_thumb = render_board_thumbnail_svg(
        next_sem,
        diagram_kind=str(existing.get("diagram_kind") or "flowchart"),
        title=next_title,
    )

    updated = (
        await session.execute(
            text(
                """
                UPDATE canvas_boards
                SET title = :title,
                    scene_json = CAST(:scene AS jsonb),
                    semantic_index_json = CAST(:sem AS jsonb),
                    thumbnail_svg = :thumb,
                    memory_summary = :mem,
                    user_memory_notes = :user_mem,
                    memory_updated_at = CASE WHEN :mem_changed THEN now() ELSE memory_updated_at END,
                    revision = revision + 1,
                    updated_at = now()
                WHERE project_uuid = :p AND board_uuid = :b
                RETURNING board_uuid, session_uuid, project_uuid, phase, title, diagram_kind,
                          ordinal, scene_json, semantic_index_json, thumbnail_svg,
                          memory_summary, user_memory_notes, memory_updated_at, revision, created_at, updated_at
                """
            ),
            {
                "p": str(project_uuid),
                "b": str(board_uuid),
                "title": next_title,
                "scene": json.dumps(next_scene),
                "sem": json.dumps(next_sem),
                "thumb": next_thumb,
                "mem": next_memory,
                "user_mem": next_user_memory,
                "mem_changed": memory_changed,
            },
        )
    ).mappings().one()
    await session.commit()
    return _serialize_board(dict(updated))


async def update_board_memory(
    session: AsyncSession,
    *,
    project_uuid: str,
    board_uuid: str,
    memory_summary: str,
    commit: bool = False,
) -> dict[str, Any] | None:
    """Persist a concise rolling memory brief on a single canvas board without bumping scene revision."""
    clean_mem = (memory_summary or "").strip()[:2000]
    row = (
        await session.execute(
            text(
                """
                UPDATE canvas_boards
                SET memory_summary = :mem,
                    memory_updated_at = now(),
                    updated_at = now()
                WHERE project_uuid = CAST(:p AS uuid) AND board_uuid = CAST(:b AS uuid)
                RETURNING board_uuid, memory_summary, memory_updated_at
                """
            ),
            {"p": str(project_uuid), "b": str(board_uuid), "mem": clean_mem},
        )
    ).mappings().first()
    if commit:
        await session.commit()
    if row is None:
        return None
    return {
        "board_uuid": str(row["board_uuid"]),
        "memory_summary": str(row.get("memory_summary") or ""),
        "memory_updated_at": _iso_or_none(row.get("memory_updated_at")),
    }


async def delete_board(
    session: AsyncSession,
    *,
    project_uuid: str,
    board_uuid: str,
) -> dict[str, Any]:
    existing = (
        await session.execute(
            text(
                """
                SELECT board_uuid, session_uuid
                FROM canvas_boards
                WHERE project_uuid = :p AND board_uuid = :b
                """
            ),
            {"p": str(project_uuid), "b": str(board_uuid)},
        )
    ).mappings().first()
    if existing is None:
        raise LookupError("Canvas board not found")

    session_uuid = str(existing["session_uuid"])
    all_boards = await _load_boards(session, session_uuid)
    if len(all_boards) <= 1:
        raise ValueError("Cannot delete the only remaining board in a canvas session")

    await session.execute(
        text("DELETE FROM canvas_boards WHERE project_uuid = :p AND board_uuid = :b"),
        {"p": str(project_uuid), "b": str(board_uuid)},
    )
    remaining = [b for b in all_boards if b["board_uuid"] != str(board_uuid)]
    next_active = remaining[0]["board_uuid"] if remaining else None
    await session.execute(
        text(
            """
            UPDATE canvas_sessions
            SET active_board_uuid = CASE
                WHEN active_board_uuid = CAST(:b AS uuid) THEN CAST(:next_b AS uuid)
                ELSE active_board_uuid
            END,
            updated_at = now()
            WHERE session_uuid = :s
            """
        ),
        {"b": str(board_uuid), "next_b": next_active, "s": session_uuid},
    )
    await session.commit()
    return {"deleted": True, "board_uuid": str(board_uuid), "active_board_uuid": next_active}


async def apply_canvas_action(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    req: CanvasActionRequest,
) -> dict[str, Any]:
    """Handle phase switching, board switching, Adopt/Skip card actions, and feature status updates."""
    sess = await get_or_create_canvas_session(
        session,
        project_uuid=project_uuid,
        user_uuid=user_uuid,
        session_uuid=req.session_uuid,
        convo_uuid=req.convo_uuid,
    )
    session_uuid = sess["session_uuid"]
    state = dict(sess["state"])
    boards = list(sess["boards"])
    phase = sess["phase"]
    active_board_uuid = sess["active_board_uuid"]
    graph_result: dict[str, Any] | None = None
    created_board: dict[str, Any] | None = None

    if req.action == "switch_phase":
        if not req.phase:
            raise ValueError("phase is required for switch_phase")
        phase = req.phase
        phase_boards = [b for b in boards if b["phase"] == phase]
        if not phase_boards:
            default_title = "System Architecture" if phase == "system_design" else "User Journey"
            default_kind: DiagramKind = "architecture" if phase == "system_design" else "flowchart"
            created_board = await _insert_board(
                session,
                session_uuid=session_uuid,
                project_uuid=str(project_uuid),
                phase=phase,
                title=default_title,
                diagram_kind=default_kind,
                ordinal=0,
            )
            active_board_uuid = created_board["board_uuid"]
        else:
            active_board_uuid = phase_boards[0]["board_uuid"]

    elif req.action == "switch_board":
        if not req.board_uuid:
            raise ValueError("board_uuid is required for switch_board")
        target = next((b for b in boards if b["board_uuid"] == req.board_uuid), None)
        if target is None:
            raise LookupError("Target board not found")
        active_board_uuid = target["board_uuid"]
        phase = target["phase"]

    elif req.action in ("adopt_card", "skip_card"):
        if not req.card_id:
            raise ValueError("card_id is required")
        cards = [dict(c) for c in state.get("cards", [])]
        target_card_dict = next((c for c in cards if c.get("card_id") == req.card_id), None)
        if target_card_dict is None:
            raise LookupError("Discovery card not found")
        verb = "adopt" if req.action == "adopt_card" else "skip"
        target_card_dict["status"] = "adopted" if verb == "adopt" else "skipped"
        if req.option_id:
            target_card_dict["chosen_option_id"] = req.option_id
        state["cards"] = cards
        card_obj = CanvasCard.model_validate(target_card_dict)
        graph_result = await sync_card_action_to_graph(
            session,
            project_uuid=str(project_uuid),
            session_uuid=session_uuid,
            user_uuid=user_uuid,
            convo_uuid=sess["convo_uuid"],
            card=card_obj,
            action=verb,
            option_id=req.option_id,
        )

    elif req.action == "update_feature_status":
        if not req.feature_id or not req.feature_status:
            raise ValueError("feature_id and feature_status are required")
        features = [dict(f) for f in state.get("features", [])]
        updated_any = False
        for f in features:
            if f.get("id") == req.feature_id:
                f["status"] = req.feature_status
                updated_any = True
        if not updated_any:
            raise LookupError("Feature item not found")
        state["features"] = features

    elif req.action == "dismiss_questions":
        if req.question_ids:
            drop_ids = {str(x).strip() for x in req.question_ids if str(x).strip()}
            state["pending_questions"] = [
                q
                for q in (state.get("pending_questions") or [])
                if isinstance(q, dict) and str(q.get("id") or "") not in drop_ids
            ]
        else:
            state["pending_questions"] = []

    await session.execute(
        text(
            """
            UPDATE canvas_sessions
            SET phase = :phase,
                active_board_uuid = CAST(:b AS uuid),
                state_json = CAST(:st AS jsonb),
                updated_at = now()
            WHERE session_uuid = :s
            """
        ),
        {
            "phase": phase,
            "b": active_board_uuid,
            "st": json.dumps(state),
            "s": session_uuid,
        },
    )
    await session.commit()

    if created_board is not None:
        boards.append(created_board)
    refreshed = {
        **sess,
        "phase": phase,
        "active_board_uuid": active_board_uuid,
        "state": state,
        "boards": boards,
        "graph_node_count": (
            graph_result["total_nodes"]
            if graph_result and graph_result.get("total_nodes") is not None
            else sess["graph_node_count"]
        ),
    }
    return {
        "session": refreshed,
        "created_board": created_board,
        "graph_sync": graph_result,
    }


class CanvasRevisionConflictError(RuntimeError):
    """Raised when a board save specifies a stale optimistic revision."""


async def sync_canvas_session_to_graph(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    session_uuid: str | None = None,
    convo_uuid: str | None = None,
) -> dict[str, Any]:
    """Manually commit staged canvas graph updates to the Knowledge Graph."""
    sess = await get_or_create_canvas_session(
        session,
        project_uuid=str(project_uuid),
        user_uuid=str(user_uuid),
        session_uuid=session_uuid,
        convo_uuid=convo_uuid,
    )
    resolved_session_uuid = str(sess["session_uuid"])
    state: dict[str, Any] = dict(sess.get("state") or {})
    pending = state.get("pending_graph_updates")
    pending_nodes = [dict(n) for n in (pending.get("nodes") or []) if isinstance(n, dict)] if isinstance(pending, dict) else []
    pending_edges = [dict(e) for e in (pending.get("edges") or []) if isinstance(e, dict)] if isinstance(pending, dict) else []
    last_msg_uuid = pending.get("last_message_uuid") if isinstance(pending, dict) else None

    if not pending_nodes and not pending_edges:
        invalidate_allowed_nodes_cache(str(project_uuid))
        invalidate_project_cache(str(project_uuid))
        total = await count_project_graph_nodes(session, project_uuid=str(project_uuid))
        return {
            "synced_nodes": [],
            "synced_edges": [],
            "total_nodes": total,
            "pending_nodes": 0,
            "pending_edges": 0,
            "warnings": [],
            "backend": "neo4j" if settings.neo4j_enabled else "postgres",
        }

    kg_res = await sync_canvas_graph_updates(
        session,
        project_uuid=str(project_uuid),
        session_uuid=resolved_session_uuid,
        message_uuid=str(last_msg_uuid) if last_msg_uuid else None,
        user_uuid=str(user_uuid),
        convo_uuid=sess.get("convo_uuid"),
        nodes=pending_nodes,
        edges=pending_edges,
    )
    synced_nodes = kg_res.get("synced_nodes") or []
    synced_edges = kg_res.get("synced_edges") or []
    warnings = kg_res.get("warnings") or []
    # Only clear pending updates that actually succeeded (preserve staged updates on total sync failure).
    if synced_nodes or synced_edges or not warnings:
        synced_node_names = {str(n.get("name") or "").strip().lower() for n in synced_nodes}
        remaining_nodes = [
            n for n in pending_nodes if str(n.get("name") or "").strip().lower() not in synced_node_names
        ]
        remaining_edges = [] if synced_edges or not pending_edges else pending_edges
        state["pending_graph_updates"] = {
            "nodes": remaining_nodes,
            "edges": remaining_edges,
            "last_message_uuid": last_msg_uuid,
        }
    await session.execute(
        text(
            """
            UPDATE canvas_sessions
            SET state_json = CAST(:st AS jsonb),
                updated_at = now()
            WHERE session_uuid = :s
            """
        ),
        {"st": json.dumps(state), "s": resolved_session_uuid},
    )
    if hasattr(session, "commit"):
        await session.commit()
    invalidate_allowed_nodes_cache(str(project_uuid))
    invalidate_project_cache(str(project_uuid))

    rem_pending = state.get("pending_graph_updates") or {}
    return {
        "synced_nodes": synced_nodes,
        "synced_edges": synced_edges,
        "total_nodes": kg_res.get("total_nodes", sess.get("graph_node_count", 0)),
        "pending_nodes": len(rem_pending.get("nodes") or []),
        "pending_edges": len(rem_pending.get("edges") or []),
        "warnings": warnings,
        "backend": "neo4j" if settings.neo4j_enabled else "postgres",
    }


async def sync_project_graph_to_postgres(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
) -> dict[str, Any]:
    """Commit all staged canvas graph updates for `project_uuid` into PostgreSQL and refresh caches."""
    p_str = str(project_uuid)
    rows = (
        await session.execute(
            text(
                """
                SELECT session_uuid, convo_uuid, state_json
                FROM canvas_sessions
                WHERE project_uuid = :p
                ORDER BY updated_at DESC
                """
            ),
            {"p": p_str},
        )
    ).mappings().all()

    total_synced_nodes = 0
    total_synced_edges = 0
    warnings: list[str] = []
    for row in rows:
        raw_state = row.get("state_json")
        state: dict[str, Any] = dict(raw_state) if isinstance(raw_state, dict) else {}
        pending = state.get("pending_graph_updates")
        if not isinstance(pending, dict):
            continue
        p_nodes = [dict(n) for n in (pending.get("nodes") or []) if isinstance(n, dict)]
        p_edges = [dict(e) for e in (pending.get("edges") or []) if isinstance(e, dict)]
        if not p_nodes and not p_edges:
            continue
        res = await sync_canvas_session_to_graph(
            session,
            project_uuid=p_str,
            user_uuid=str(user_uuid),
            session_uuid=str(row["session_uuid"]),
            convo_uuid=str(row["convo_uuid"]) if row.get("convo_uuid") else None,
        )
        total_synced_nodes += len(res.get("synced_nodes") or [])
        total_synced_edges += len(res.get("synced_edges") or [])
        warnings.extend(res.get("warnings") or [])

    invalidate_allowed_nodes_cache(p_str)
    invalidate_project_cache(p_str)

    counts = (
        await session.execute(
            text(
                """
                SELECT
                    (SELECT count(*) FROM nodes WHERE project_uuid = :p) AS total_nodes,
                    (SELECT count(*) FROM edges WHERE project_uuid = :p) AS total_edges
                """
            ),
            {"p": p_str},
        )
    ).mappings().first()

    return {
        "backend": "postgres",
        "neo4j_enabled": bool(settings.neo4j_enabled),
        "applied": total_synced_nodes + total_synced_edges,
        "synced_nodes": total_synced_nodes,
        "synced_edges": total_synced_edges,
        "total_nodes": int((counts or {}).get("total_nodes") or 0),
        "total_edges": int((counts or {}).get("total_edges") or 0),
        "warnings": warnings,
    }


def strip_internal_canvas_state(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow copy of a serialized canvas session payload without heavy internal turn checkpoints."""
    if not isinstance(payload, dict):
        return payload
    state = payload.get("state")
    if isinstance(state, dict) and "turn_checkpoints" in state:
        clean_state = {k: v for k, v in state.items() if k != "turn_checkpoints"}
        return {**payload, "state": clean_state}
    return payload


async def rewind_canvas_turn(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    message_uuid: str,
    session_uuid: str | None = None,
    convo_uuid: str | None = None,
    include_target: bool = True,
) -> dict[str, Any]:
    """Rewind a Discovery Canvas thread to `message_uuid`, undoing board & session edits from that turn onward."""
    p_str = str(project_uuid)
    u_str = str(user_uuid)
    sess = await get_or_create_canvas_session(
        session,
        project_uuid=p_str,
        user_uuid=u_str,
        session_uuid=session_uuid,
        convo_uuid=convo_uuid,
        include_all_scenes=True,
    )
    resolved_session_uuid = str(sess["session_uuid"])
    resolved_convo_uuid = str(convo_uuid or sess["convo_uuid"])

    from src.kc.modules.chat.conversations import rewind_conversation_messages

    msg_res = await rewind_conversation_messages(
        session,
        project_uuid=p_str,
        convo_uuid=resolved_convo_uuid,
        user_uuid=u_str,
        message_uuid=str(message_uuid),
        include_target=include_target,
    )
    deleted_set = set(msg_res["deleted_message_uuids"])
    target_str = str(message_uuid)

    state: dict[str, Any] = dict(sess.get("state") or {})
    raw_checkpoints = [
        dict(cp)
        for cp in (state.get("turn_checkpoints") or [])
        if isinstance(cp, dict) and cp.get("human_message_uuid")
    ]

    matched_idx: int | None = None
    for idx, cp in enumerate(raw_checkpoints):
        cp_msg = str(cp.get("human_message_uuid") or "")
        if cp_msg in deleted_set or (not include_target and cp_msg == target_str):
            matched_idx = idx
            break

    board_edits_reverted = False
    if matched_idx is not None:
        cp = raw_checkpoints[matched_idx]
        kept_checkpoints = raw_checkpoints[:matched_idx]
        raw_snap_boards = cp.get("boards")
        snap_boards: dict[str, Any] = raw_snap_boards if isinstance(raw_snap_boards, dict) else {}
        kept_board_uuids = [
            str(bid) for bid in (cp.get("board_uuids") or []) if str(bid)
        ]
        raw_snap_state = cp.get("state_snapshot")
        snap_state: dict[str, Any] = raw_snap_state if isinstance(raw_snap_state, dict) else {}
        next_phase = str(cp.get("phase") or sess.get("phase") or "inception")
        next_active_board = str(cp.get("active_board_uuid") or "") or (
            kept_board_uuids[0] if kept_board_uuids else sess.get("active_board_uuid")
        )

        # Restore each board that existed at checkpoint time.
        current_board_ids = {str(b["board_uuid"]) for b in (sess.get("boards") or [])}
        for b_id, b_snap in snap_boards.items():
            if not isinstance(b_snap, dict):
                continue
            sem_idx = b_snap.get("semantic_index_json") if isinstance(b_snap.get("semantic_index_json"), dict) else {}
            scene_obj = b_snap.get("scene_json") if isinstance(b_snap.get("scene_json"), dict) else {}
            title_val = str(b_snap.get("title") or "Untitled Board")
            kind_val = str(b_snap.get("diagram_kind") or "flowchart")
            phase_val = str(b_snap.get("phase") or "inception")
            thumb = render_board_thumbnail_svg(sem_idx, diagram_kind=kind_val, title=title_val)
            if b_id in current_board_ids:
                await session.execute(
                    text(
                        """
                        UPDATE canvas_boards
                        SET phase = :phase,
                            title = :title,
                            diagram_kind = :kind,
                            semantic_index_json = CAST(:sem AS jsonb),
                            scene_json = CAST(:scene AS jsonb),
                            thumbnail_svg = :thumb,
                            memory_summary = :mem,
                            user_memory_notes = :notes,
                            revision = revision + 1,
                            updated_at = now()
                        WHERE board_uuid = :b AND project_uuid = :p
                        """
                    ),
                    {
                        "phase": phase_val,
                        "title": title_val,
                        "kind": kind_val,
                        "sem": json.dumps(sem_idx, default=str),
                        "scene": json.dumps(scene_obj, default=str),
                        "thumb": thumb,
                        "mem": str(b_snap.get("memory_summary") or ""),
                        "notes": str(b_snap.get("user_memory_notes") or ""),
                        "b": b_id,
                        "p": p_str,
                    },
                )

        # Restore session active_board_uuid & phase BEFORE removing any boards created after the checkpoint.
        restored_state: dict[str, Any] = {
            **state,
            "phase_ready": bool(snap_state.get("phase_ready", False)),
            "vault_ready": bool(snap_state.get("vault_ready", False)),
            "features": snap_state.get("features") or [],
            "cards": snap_state.get("cards") or [],
            "pending_questions": snap_state.get("pending_questions") or [],
            "turn_checkpoints": kept_checkpoints,
        }
        if "dossier" in snap_state and snap_state["dossier"] is not None:
            restored_state["dossier"] = snap_state["dossier"]
        if "pending_graph_updates" in snap_state:
            if snap_state["pending_graph_updates"] is not None:
                restored_state["pending_graph_updates"] = snap_state["pending_graph_updates"]
            else:
                restored_state.pop("pending_graph_updates", None)
        restored_state.pop("checkpoint_message_uuids", None)

        await session.execute(
            text(
                """
                UPDATE canvas_sessions
                SET phase = :phase,
                    active_board_uuid = CAST(:ab AS uuid),
                    state_json = CAST(:st AS jsonb),
                    updated_at = now()
                WHERE session_uuid = :s
                """
            ),
            {
                "phase": next_phase,
                "ab": next_active_board if next_active_board in current_board_ids else None,
                "st": json.dumps(restored_state, default=str),
                "s": resolved_session_uuid,
            },
        )

        # Delete any boards that were newly created after the checkpoint (keeping at least 1 board).
        kept_set = set(kept_board_uuids)
        extra_boards = [
            b_id for b_id in current_board_ids if kept_set and b_id not in kept_set
        ]
        if extra_boards and len(current_board_ids) - len(extra_boards) >= 1:
            await session.execute(
                text(
                    """
                    DELETE FROM canvas_boards
                    WHERE session_uuid = :s
                      AND project_uuid = :p
                      AND board_uuid = ANY(CAST(:ids AS uuid[]))
                    """
                ),
                {"s": resolved_session_uuid, "p": p_str, "ids": extra_boards},
            )

        board_edits_reverted = True

    if hasattr(session, "commit"):
        await session.commit()
    invalidate_project_cache(p_str)

    refreshed = await get_or_create_canvas_session(
        session,
        project_uuid=p_str,
        user_uuid=u_str,
        session_uuid=resolved_session_uuid,
        convo_uuid=resolved_convo_uuid,
        include_all_scenes=True,
    )
    return {
        "session": strip_internal_canvas_state(refreshed),
        "deleted_count": msg_res["deleted_count"],
        "deleted_message_uuids": msg_res["deleted_message_uuids"],
        "restored_prompt": msg_res["restored_prompt"],
        "board_edits_reverted": board_edits_reverted,
    }
