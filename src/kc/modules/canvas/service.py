"""Persistence and state management for Interactive Discovery Canvas sessions and boards."""
from __future__ import annotations

import json
import re
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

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
from src.kc.modules.chat.turns import canvas_turn_manager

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


def _serialize_board(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "board_uuid": str(row["board_uuid"]),
        "session_uuid": str(row["session_uuid"]),
        "project_uuid": str(row["project_uuid"]),
        "phase": str(row["phase"]),
        "title": str(row["title"]),
        "diagram_kind": str(row["diagram_kind"]),
        "ordinal": int(row.get("ordinal") or 0),
        "scene_json": _sanitize_scene_json(row.get("scene_json")),
        "semantic_index_json": _parse_json_obj(
            row.get("semantic_index_json"), _default_semantic_index()
        ),
        "revision": int(row.get("revision") or 1),
        "created_at": _iso_or_none(row.get("created_at")),
        "updated_at": _iso_or_none(row.get("updated_at")),
    }


def _serialize_session(
    row: dict[str, Any],
    *,
    project_name: str,
    boards: list[dict[str, Any]],
    messages: list[dict[str, Any]],
    graph_node_count: int,
) -> dict[str, Any]:
    state = _parse_json_obj(row.get("state_json"), _default_session_state())
    state.setdefault("features", [])
    # Never re-surface deprecated phase_transition ("Ready for System Design") cards.
    raw_cards_val = state.get("cards")
    raw_cards = raw_cards_val if isinstance(raw_cards_val, list) else []
    state["cards"] = [
        c for c in raw_cards if not (isinstance(c, dict) and c.get("kind") == "phase_transition")
    ]
    state.setdefault("phase_ready", False)
    state.setdefault("vault_ready", False)

    project_uuid = str(row["project_uuid"])
    active_handle = canvas_turn_manager.get_active_for_project(project_uuid)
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

    pending_qs = state.get("pending_questions")
    if isinstance(pending_qs, list) and pending_qs:
        pending_msg_id = state.get("pending_questions_message_uuid")
        if turn_in_flight_or_answered or (
            pending_msg_id and last_answered_ai_id and last_answered_ai_id != str(pending_msg_id)
        ):
            state["pending_questions"] = []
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

    return {
        "session_uuid": str(row["session_uuid"]),
        "project_uuid": project_uuid,
        "project_name": project_name,
        "convo_uuid": str(row["convo_uuid"]),
        "phase": str(row["phase"]),
        "active_board_uuid": str(row["active_board_uuid"]) if row.get("active_board_uuid") else None,
        "active_turn_id": active_turn_id,
        "state": state,
        "boards": boards,
        "messages": messages,
        "graph_node_count": graph_node_count,
        "created_at": _iso_or_none(row.get("created_at")),
        "updated_at": _iso_or_none(row.get("updated_at")),
    }


async def _load_boards(session: AsyncSession, session_uuid: str) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            text(
                """
                SELECT board_uuid, session_uuid, project_uuid, phase, title, diagram_kind,
                       ordinal, scene_json, semantic_index_json, revision, created_at, updated_at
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
) -> dict[str, Any]:
    board_uuid = str(uuid.uuid4())
    sem = dict(semantic_index or _default_semantic_index())
    if sem.get("nodes") and not sem.get("mermaid"):
        sem["mermaid"] = semantic_index_to_mermaid(sem)
    row = (
        await session.execute(
            text(
                """
                INSERT INTO canvas_boards (
                    board_uuid, session_uuid, project_uuid, phase, title, diagram_kind,
                    ordinal, scene_json, semantic_index_json, revision
                )
                VALUES (
                    :b, :s, :p, :phase, :title, :kind,
                    :ord, CAST(:scene AS jsonb), CAST(:sem AS jsonb), 1
                )
                RETURNING board_uuid, session_uuid, project_uuid, phase, title, diagram_kind,
                          ordinal, scene_json, semantic_index_json, revision, created_at, updated_at
                """
            ),
            {
                "b": board_uuid,
                "s": str(session_uuid),
                "p": str(project_uuid),
                "phase": phase,
                "title": title.strip()[:100],
                "kind": diagram_kind,
                "ord": ordinal,
                "scene": json.dumps(_default_scene_json()),
                "sem": json.dumps(sem),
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
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Insert a conversation, canvas_session, and initial User Journey board."""
    convo_uuid = str(uuid.uuid4())
    await session.execute(
        text(
            """
            INSERT INTO conversations (convo_uuid, project_uuid, created_by, title, visibility)
            VALUES (:c, :p, :u, :t, 'shared')
            """
        ),
        {
            "c": convo_uuid,
            "p": project_uuid,
            "u": str(user_uuid),
            "t": f"Discovery Canvas — {project_name}"[:120],
        },
    )

    session_uuid = str(uuid.uuid4())
    sess_row = (
        await session.execute(
            text(
                """
                INSERT INTO canvas_sessions (
                    session_uuid, project_uuid, convo_uuid, phase, state_json, created_by
                )
                VALUES (:s, :p, :c, 'inception', CAST(:st AS jsonb), :u)
                RETURNING session_uuid, project_uuid, convo_uuid, phase, active_board_uuid,
                          state_json, created_at, updated_at
                """
            ),
            {
                "s": session_uuid,
                "p": project_uuid,
                "c": convo_uuid,
                "st": json.dumps(_default_session_state()),
                "u": str(user_uuid),
            },
        )
    ).mappings().one()

    board = await _insert_board(
        session,
        session_uuid=session_uuid,
        project_uuid=project_uuid,
        phase="inception",
        title="User Journey",
        diagram_kind="flowchart",
        ordinal=0,
    )
    await session.execute(
        text("UPDATE canvas_sessions SET active_board_uuid = :b WHERE session_uuid = :s"),
        {"b": board["board_uuid"], "s": session_uuid},
    )
    await session.commit()

    sess_dict = dict(sess_row)
    sess_dict["active_board_uuid"] = board["board_uuid"]
    return sess_dict, board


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

    sess_dict, board = await _create_canvas_session_with_default_board(
        session,
        project_uuid=project_uuid,
        project_name=project_name,
        user_uuid=user_uuid,
    )
    return _serialize_session(
        sess_dict,
        project_name=project_name,
        boards=[board],
        messages=[],
        graph_node_count=0,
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


async def get_or_create_canvas_session(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
) -> dict[str, Any]:
    """Load an existing canvas session for `project_uuid` in a single DB round-trip, or initialize one automatically."""
    p_str = str(project_uuid)
    bundle = (
        await session.execute(
            text(
                """
                SELECT
                    p.name AS project_name,
                    cs.session_uuid,
                    cs.project_uuid,
                    cs.convo_uuid,
                    cs.phase,
                    cs.active_board_uuid,
                    cs.state_json,
                    cs.created_at,
                    cs.updated_at,
                    (SELECT count(*) FROM nodes n WHERE n.project_uuid = p.project_uuid) AS graph_node_count,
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
                                    'scene_json', b.scene_json,
                                    'semantic_index_json', b.semantic_index_json,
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
                                WHERE convo_uuid = cs.convo_uuid
                                ORDER BY created_at ASC
                                LIMIT 100
                            ) m
                        ),
                        '[]'::jsonb
                    ) AS messages_json
                FROM projects p
                LEFT JOIN canvas_sessions cs ON cs.project_uuid = p.project_uuid
                WHERE p.project_uuid = :p AND p.deleted_at IS NULL
                """
            ),
            {"p": p_str},
        )
    ).mappings().first()

    if bundle is None:
        raise LookupError("Project not found")

    project_name = str(bundle["project_name"])
    node_count = int(bundle.get("graph_node_count") or 0)

    if bundle.get("session_uuid") is None:
        sess_dict, board = await _create_canvas_session_with_default_board(
            session,
            project_uuid=p_str,
            project_name=project_name,
            user_uuid=user_uuid,
        )
        boards = [board]
        messages: list[dict[str, Any]] = []
    else:
        sess_dict = dict(bundle)
        raw_boards = bundle.get("boards_json") or []
        if isinstance(raw_boards, str):
            raw_boards = json.loads(raw_boards)
        boards = [_serialize_board(dict(r)) for r in raw_boards]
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

    return _serialize_session(
        sess_dict,
        project_name=project_name,
        boards=boards,
        messages=messages,
        graph_node_count=node_count,
    )


async def create_board(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    phase: CanvasPhase,
    title: str,
    diagram_kind: DiagramKind,
) -> dict[str, Any]:
    sess = await get_or_create_canvas_session(
        session, project_uuid=project_uuid, user_uuid=user_uuid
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
                       ordinal, scene_json, semantic_index_json, revision, created_at, updated_at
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
    if next_sem.get("nodes"):
        next_sem["mermaid"] = semantic_index_to_mermaid(next_sem)
    elif "mermaid" not in next_sem:
        next_sem["mermaid"] = ""

    updated = (
        await session.execute(
            text(
                """
                UPDATE canvas_boards
                SET title = :title,
                    scene_json = CAST(:scene AS jsonb),
                    semantic_index_json = CAST(:sem AS jsonb),
                    revision = revision + 1,
                    updated_at = now()
                WHERE project_uuid = :p AND board_uuid = :b
                RETURNING board_uuid, session_uuid, project_uuid, phase, title, diagram_kind,
                          ordinal, scene_json, semantic_index_json, revision, created_at, updated_at
                """
            ),
            {
                "p": str(project_uuid),
                "b": str(board_uuid),
                "title": next_title,
                "scene": json.dumps(next_scene),
                "sem": json.dumps(next_sem),
            },
        )
    ).mappings().one()
    await session.commit()
    return _serialize_board(dict(updated))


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
        session, project_uuid=project_uuid, user_uuid=user_uuid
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
        state["pending_questions"] = []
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


_BOARD_NODE_KIND_TO_GRAPH_TYPE: dict[str, str] = {
    "actor": "ExternalEntity",
    "external": "ExternalEntity",
    "process": "Module",
    "module": "Module",
    "decision": "Decision",
    "store": "DataStore",
    "runtime": "Runtime",
}


async def sync_canvas_session_to_graph(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
) -> dict[str, Any]:
    """Manually commit staged canvas graph updates (or current board/dossier state) to the Knowledge Graph."""
    sess = await get_or_create_canvas_session(
        session, project_uuid=str(project_uuid), user_uuid=str(user_uuid)
    )
    session_uuid = sess["session_uuid"]
    state: dict[str, Any] = dict(sess.get("state") or {})
    pending = state.get("pending_graph_updates")
    pending_nodes = [dict(n) for n in (pending.get("nodes") or []) if isinstance(n, dict)] if isinstance(pending, dict) else []
    pending_edges = [dict(e) for e in (pending.get("edges") or []) if isinstance(e, dict)] if isinstance(pending, dict) else []
    last_msg_uuid = pending.get("last_message_uuid") if isinstance(pending, dict) else None

    # Fallback: if no staged deltas exist yet (e.g. user edited the board directly), derive nodes/edges
    # from the active board's semantic_index + agreed dossier features so the button always works cleanly.
    if not pending_nodes and not pending_edges:
        boards = list(sess.get("boards") or [])
        active_board = next((b for b in boards if b.get("board_uuid") == sess.get("active_board_uuid")), None) or (
            boards[0] if boards else None
        )
        id_to_label: dict[str, str] = {}
        if active_board:
            sem = active_board.get("semantic_index_json") or {}
            for bn in sem.get("nodes") or []:
                if not isinstance(bn, dict):
                    continue
                lbl = str(bn.get("label") or "").strip()
                nid = str(bn.get("id") or "").strip()
                if not lbl:
                    continue
                if nid:
                    id_to_label[nid] = lbl
                gtype = _BOARD_NODE_KIND_TO_GRAPH_TYPE.get(str(bn.get("kind") or "module").lower(), "Module")
                pending_nodes.append(
                    {
                        "name": lbl[:100],
                        "type": gtype,
                        "status": "agreed",
                        "summary": f"{active_board.get('title') or 'Canvas'} ({active_board.get('phase') or 'inception'}) component",
                    }
                )
            for be in sem.get("edges") or []:
                if not isinstance(be, dict):
                    continue
                src_l = id_to_label.get(str(be.get("source") or "").strip())
                dst_l = id_to_label.get(str(be.get("target") or "").strip())
                if src_l and dst_l and src_l != dst_l:
                    pending_edges.append(
                        {
                            "src_name": src_l,
                            "dst_name": dst_l,
                            "type": "FLOWS_TO",
                            "summary": str(be.get("label") or "")[:120],
                        }
                    )
        for feat in state.get("features") or []:
            if isinstance(feat, dict) and str(feat.get("title") or "").strip():
                pending_nodes.append(
                    {
                        "name": str(feat["title"]).strip()[:100],
                        "type": "Requirement",
                        "status": str(feat.get("status") or "open"),
                        "summary": str(feat.get("description") or feat["title"]).strip()[:240],
                    }
                )

    if not pending_nodes and not pending_edges:
        total = await count_project_graph_nodes(session, project_uuid=str(project_uuid))
        return {
            "synced_nodes": [],
            "synced_edges": [],
            "total_nodes": total,
            "pending_nodes": 0,
            "pending_edges": 0,
            "warnings": [],
        }

    kg_res = await sync_canvas_graph_updates(
        session,
        project_uuid=str(project_uuid),
        session_uuid=session_uuid,
        message_uuid=str(last_msg_uuid) if last_msg_uuid else None,
        user_uuid=str(user_uuid),
        convo_uuid=sess.get("convo_uuid"),
        nodes=pending_nodes,
        edges=pending_edges,
    )
    state["pending_graph_updates"] = {"nodes": [], "edges": [], "last_message_uuid": last_msg_uuid}
    await session.execute(
        text(
            """
            UPDATE canvas_sessions
            SET state_json = CAST(:st AS jsonb),
                updated_at = now()
            WHERE session_uuid = :s
            """
        ),
        {"st": json.dumps(state), "s": session_uuid},
    )
    if hasattr(session, "commit"):
        await session.commit()

    return {
        "synced_nodes": kg_res.get("synced_nodes") or [],
        "synced_edges": kg_res.get("synced_edges") or [],
        "total_nodes": kg_res.get("total_nodes", sess.get("graph_node_count", 0)),
        "pending_nodes": 0,
        "pending_edges": 0,
        "warnings": kg_res.get("warnings") or [],
    }
