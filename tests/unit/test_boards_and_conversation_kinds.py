"""Unit tests for 2 conversation types (normal vs canvas), board limits, thumbnails, lazy loading, and Boards Dashboard."""
from __future__ import annotations

from typing import Any

import pytest


class _FakeMappings:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def all(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def first(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def one(self) -> dict[str, Any]:
        return self._rows[0]


class _FakeResult:
    def __init__(self, rows: list[dict[str, Any]] | None = None, scalar: Any = None) -> None:
        self._rows = rows or []
        self._scalar = scalar

    def mappings(self) -> _FakeMappings:
        return _FakeMappings(self._rows)

    def scalar_one_or_none(self) -> Any:
        return self._scalar

    def scalar_one(self) -> Any:
        return self._scalar


def test_board_thumbnail_svg_and_starter_templates():
    from src.kc.modules.canvas.thumbnails import (
        render_board_thumbnail_svg,
        resolve_starter_template,
    )

    blank_svg = render_board_thumbnail_svg({}, diagram_kind="architecture", title="Core <API> & Auth")
    assert blank_svg.startswith("<svg ")
    assert blank_svg.endswith("</svg>")
    assert "Core &lt;API&gt; &amp; Auth" in blank_svg
    assert "ARCHITECTURE" in blank_svg

    populated_svg = render_board_thumbnail_svg(
        {
            "direction": "LR",
            "frames": [{"id": "f1", "label": "1. Client"}, {"id": "f2", "label": "2. Backend"}],
            "nodes": [
                {"id": "u", "label": "Web User", "kind": "actor", "group_id": "f1"},
                {"id": "api", "label": "Gateway API", "kind": "module", "group_id": "f2"},
                {"id": "db", "label": "Postgres DB", "kind": "store", "group_id": "f2"},
            ],
            "edges": [
                {"id": "e1", "source": "u", "target": "api", "label": "calls"},
                {"id": "e2", "source": "api", "target": "db", "style": "dashed"},
            ],
        },
        diagram_kind="architecture",
        title="System Arch",
    )
    assert populated_svg.startswith("<svg ")
    assert "Web User" in populated_svg
    assert "Gateway API" in populated_svg
    assert 'stroke-dasharray="3 2"' in populated_svg

    assert len(resolve_starter_template("blank")) == 1
    assert len(resolve_starter_template("product_starter")) == 2
    assert len(resolve_starter_template("system_blueprint")) == 3


@pytest.mark.asyncio
async def test_board_limits_enforcement_and_http_409_mapping():
    import main as main_mod
    from src.kc.modules.canvas.service import (
        CanvasBoardLimitError,
        _assert_board_limits,
    )

    class CountSession:
        def __init__(self, sess_cnt: int, proj_cnt: int) -> None:
            self._sess_cnt = sess_cnt
            self._proj_cnt = proj_cnt

        async def execute(self, stmt, params=None):
            return _FakeResult([{"session_count": self._sess_cnt, "project_count": self._proj_cnt}])

    # Batch cap (>3)
    with pytest.raises(CanvasBoardLimitError) as batch_exc:
        await _assert_board_limits(
            CountSession(0, 0),  # type: ignore[arg-type]
            project_uuid="proj-1",
            session_uuid="sess-1",
            adding=4,
        )
    assert batch_exc.value.scope == "batch"
    http_err = main_mod._http_error_for_domain_exc(batch_exc.value)
    assert http_err is not None and http_err.status_code == 409
    assert http_err.detail["code"] == "BOARD_LIMIT_REACHED"

    # Session cap (15)
    with pytest.raises(CanvasBoardLimitError) as sess_exc:
        await _assert_board_limits(
            CountSession(15, 20),  # type: ignore[arg-type]
            project_uuid="proj-1",
            session_uuid="sess-1",
            adding=1,
        )
    assert sess_exc.value.scope == "session"

    # Project cap (45)
    with pytest.raises(CanvasBoardLimitError) as proj_exc:
        await _assert_board_limits(
            CountSession(3, 45),  # type: ignore[arg-type]
            project_uuid="proj-1",
            session_uuid="sess-1",
            adding=1,
        )
    assert proj_exc.value.scope == "project"


@pytest.mark.asyncio
async def test_boards_dashboard_omits_scene_and_returns_thumbnails_and_limits():
    from src.kc.modules.canvas.service import _serialize_board, list_boards_dashboard

    lazy_board = _serialize_board(
        {
            "board_uuid": "b-1",
            "session_uuid": "s-1",
            "project_uuid": "p-1",
            "phase": "inception",
            "title": "Checkout Flow",
            "diagram_kind": "flowchart",
            "ordinal": 0,
            "scene_json": {"elements": [{"id": "el1", "type": "rectangle"}], "appState": {}},
            "semantic_index_json": {
                "direction": "LR",
                "frames": [],
                "nodes": [{"id": "n1", "label": "Cart"}],
                "edges": [],
            },
            "revision": 2,
        },
        include_scene=False,
    )
    assert lazy_board["scene_loaded"] is False
    assert lazy_board["scene_json"]["elements"] == []
    assert lazy_board["node_count"] == 1
    assert lazy_board["thumbnail_svg"].startswith("<svg ")

    class DashboardDb:
        async def execute(self, stmt, params=None):
            return _FakeResult(
                [
                    {
                        "board_uuid": "b-1",
                        "session_uuid": "s-1",
                        "project_uuid": "p-1",
                        "project_name": "Atlas App",
                        "convo_uuid": "c-1",
                        "conversation_title": "Checkout Redesign",
                        "project_role": "owner",
                        "phase": "inception",
                        "title": "Checkout Flow",
                        "diagram_kind": "flowchart",
                        "ordinal": 0,
                        "revision": 3,
                        "thumbnail_svg": None,
                        "fallback_sem": {
                            "direction": "LR",
                            "frames": [],
                            "nodes": [{"id": "cart", "label": "Shopping Cart", "kind": "module"}],
                            "edges": [],
                        },
                        "node_count": 1,
                        "edge_count": 0,
                        "frame_count": 0,
                        "created_at": "2026-12-18T10:00:00+00:00",
                        "updated_at": "2026-12-18T11:00:00+00:00",
                    }
                ]
            )

    dash = await list_boards_dashboard(
        DashboardDb(),  # type: ignore[arg-type]
        user_uuid="u-1",
        diagram_kind="flowchart",
        search="checkout",
    )
    assert dash["total"] == 1
    assert dash["limits"]["max_per_session"] == 15
    assert dash["limits"]["max_per_project"] == 45
    item = dash["boards"][0]
    assert "scene_json" not in item
    assert item["project_name"] == "Atlas App"
    assert item["conversation_title"] == "Checkout Redesign"
    assert item["thumbnail_svg"].startswith("<svg ")
    assert "Shopping Cart" in item["thumbnail_svg"]


@pytest.mark.asyncio
async def test_list_conversations_returns_kind_and_filters_canvas_vs_normal():
    from src.kc.modules.chat.conversations import list_conversations

    seen_params: list[dict[str, Any]] = []

    class ConvoDb:
        async def execute(self, stmt, params=None):
            seen_params.append(dict(params or {}))
            return _FakeResult(
                [
                    {
                        "convo_uuid": "c-canvas-1",
                        "project_uuid": "p-1",
                        "created_by": "u-1",
                        "title": "Novel Idea Board",
                        "visibility": "shared",
                        "kind": "canvas",
                        "session_uuid": "s-1",
                        "board_count": 3,
                        "summary": None,
                        "compacted_message_count": 0,
                        "compacted_at": None,
                        "message_count": 6,
                        "has_active_turn": False,
                        "created_at": None,
                        "updated_at": None,
                        "excluded_doc_uuids": [],
                    }
                ]
            )

    rows = await list_conversations(
        ConvoDb(),  # type: ignore[arg-type]
        project_uuid="p-1",
        user_uuid="u-1",
        kind="canvas",
    )
    assert seen_params[0]["kind"] == "canvas"
    assert len(rows) == 1
    assert rows[0]["kind"] == "canvas"
    assert rows[0]["session_uuid"] == "s-1"
    assert rows[0]["board_count"] == 3


@pytest.mark.asyncio
async def test_canvas_dashboard_and_sessions_routes_registered():
    import main as main_mod

    route_paths = {getattr(r, "path", "") for r in main_mod.app.routes}
    expected = {
        "/boards",
        "/projects/{project_uuid}/boards",
        "/projects/{project_uuid}/canvas/sessions",
        "/projects/{project_uuid}/canvas/threads",
        "/projects/{project_uuid}/canvas/threads/{convo_uuid}",
        "/projects/{project_uuid}/canvas/boards/batch",
        "/projects/{project_uuid}/canvas/boards/{board_uuid}",
        "/projects/{project_uuid}/canvas/boards/{board_uuid}/duplicate",
    }
    assert expected.issubset(route_paths)


@pytest.mark.asyncio
async def test_create_and_delete_canvas_board_threads(monkeypatch):
    from src.kc.modules.canvas import service as canvas_service
    from src.kc.modules.canvas.schemas import (
        CreateCanvasSessionRequest,
        CreateCanvasThreadRequest,
    )

    req = CreateCanvasThreadRequest(session_uuid="s-1", board_uuid="b-1")
    assert req.board_uuid == "b-1"
    sess_req = CreateCanvasSessionRequest(
        title="Cache Architecture",
        template_id="blank",
        board_title="Redis Topology",
        diagram_kind="architecture",
    )
    assert sess_req.board_title == "Redis Topology"
    assert sess_req.diagram_kind == "architecture"

    inserted_params: list[dict[str, Any]] = []
    committed = {"count": 0}

    class ThreadDb:
        async def execute(self, stmt, params=None):
            sql = str(stmt)
            p = dict(params or {})
            if "FROM canvas_boards" in sql and "WHERE project_uuid" in sql:
                return _FakeResult(
                    [{"board_uuid": "b-1", "session_uuid": "s-1", "title": "Auth Flow", "phase": "inception"}]
                )
            if "FROM canvas_sessions cs" in sql:
                return _FakeResult([{"session_uuid": "s-1", "convo_uuid": "c-primary"}])
            if "FROM conversations c" in sql and "LEFT JOIN canvas_boards b" in sql:
                return _FakeResult(
                    [
                        {
                            "convo_uuid": "c-primary",
                            "session_uuid": "s-1",
                            "board_uuid": "b-1",
                            "board_title": "Auth Flow",
                            "title": "Auth Flow — Chat 1",
                            "visibility": "shared",
                            "is_primary": True,
                            "message_count": 4,
                            "created_at": None,
                            "updated_at": None,
                        }
                    ]
                )
            if "INSERT INTO conversations" in sql:
                inserted_params.append(p)
                return _FakeResult([])
            return _FakeResult([])

        async def commit(self):
            committed["count"] += 1

    async def fake_get_session(
        session,
        *,
        project_uuid: str,
        user_uuid: str,
        session_uuid: str | None = None,
        convo_uuid: str | None = None,
        include_all_scenes: bool = True,
    ):
        return {
            "session_uuid": session_uuid,
            "project_uuid": project_uuid,
            "convo_uuid": convo_uuid,
            "thread_board_uuid": "b-1",
            "threads": [
                {"convo_uuid": "c-primary", "board_uuid": "b-1", "title": "Auth Flow — Chat 1"},
                {"convo_uuid": convo_uuid, "board_uuid": "b-1", "title": "Auth Flow — Chat 2"},
            ],
        }

    monkeypatch.setattr(canvas_service, "get_or_create_canvas_session", fake_get_session)

    created = await canvas_service.create_canvas_thread(
        ThreadDb(),  # type: ignore[arg-type]
        project_uuid="p-1",
        user_uuid="u-1",
        session_uuid="s-1",
        board_uuid="b-1",
    )
    assert committed["count"] == 1
    assert len(inserted_params) == 1
    assert inserted_params[0]["b"] == "b-1"
    assert inserted_params[0]["s"] == "s-1"
    assert inserted_params[0]["t"] == "Auth Flow — Chat 2"
    assert created["convo_uuid"] == inserted_params[0]["c"]
    assert len(created["threads"]) == 2

    class SingleThreadDeleteDb:
        async def execute(self, stmt, params=None):
            sql = str(stmt)
            if "COALESCE(c.canvas_session_uuid" in sql:
                return _FakeResult(
                    [
                        {
                            "convo_uuid": "c-only",
                            "visibility": "shared",
                            "created_by": "u-1",
                            "session_uuid": "s-1",
                            "primary_convo_uuid": "c-only",
                        }
                    ]
                )
            if "FROM conversations c" in sql and "LEFT JOIN canvas_boards b" in sql:
                return _FakeResult(
                    [
                        {
                            "convo_uuid": "c-only",
                            "session_uuid": "s-1",
                            "board_uuid": None,
                            "board_title": None,
                            "title": "Primary",
                            "visibility": "shared",
                            "is_primary": True,
                            "message_count": 0,
                            "created_at": None,
                            "updated_at": None,
                        }
                    ]
                )
            return _FakeResult([])

        async def commit(self):
            pass

    with pytest.raises(ValueError, match="only remaining chat thread"):
        await canvas_service.delete_canvas_thread(
            SingleThreadDeleteDb(),  # type: ignore[arg-type]
            project_uuid="p-1",
            convo_uuid="c-only",
            user_uuid="u-1",
        )


def test_board_memory_injected_into_prompt_and_synthesized_fallback():
    from src.kc.modules.canvas.dossier import AgileDiscoveryDossier
    from src.kc.modules.canvas.schemas import SaveBoardRequest
    from src.kc.modules.canvas.turn_engine import (
        DiscoveryTurnOutput,
        _build_turn_messages,
        synthesize_board_memory_fallback,
    )

    save_req = SaveBoardRequest(
        user_memory_notes="Must stay under $50/mo infra budget.",
        memory_summary="- JWT 15m TTL\n- Uses existing Postgres auth table",
        force=True,
    )
    assert save_req.memory_summary is not None and "JWT 15m" in save_req.memory_summary
    assert save_req.user_memory_notes is not None and "$50/mo" in save_req.user_memory_notes

    turn_out = DiscoveryTurnOutput(
        reply="Updated Auth flow.",
        board_memory_update="- Board goal: Auth & token rotation\n- Links to existing Postgres users table",
    )
    assert "Auth & token rotation" in turn_out.board_memory_update

    active_board = {
        "board_uuid": "b-auth",
        "phase": "system_design",
        "title": "Auth Architecture",
        "diagram_kind": "architecture",
        "user_memory_notes": "Offline decision: keep sessions stateless on Cloud Run.",
        "memory_summary": "- 15m JWTs with Redis refresh rotation\n- Connects to existing FastAPI auth middleware",
        "semantic_index_json": {
            "direction": "LR",
            "frames": [{"id": "f1", "label": "Edge"}, {"id": "f2", "label": "Core"}],
            "nodes": [{"id": "gw", "label": "API Gateway", "kind": "module", "group_id": "f1"}],
            "edges": [],
        },
    }
    sibling_board = {
        "board_uuid": "b-billing",
        "phase": "system_design",
        "title": "Billing Flow",
        "diagram_kind": "dfd",
        "memory_summary": "- Stripe webhook idempotency via event_id",
        "semantic_index_json": {"direction": "LR", "frames": [], "nodes": [], "edges": []},
    }
    msgs = _build_turn_messages(
        phase="system_design",
        project_name="CosmoGraph",
        boards=[active_board, sibling_board],
        active_board=active_board,
        dossier=AgileDiscoveryDossier(),
        digest=None,
        existing_graph_nodes=[{"name": "FastAPI Auth Middleware", "type": "Module", "status": "agreed"}],
        open_questions=[{"id": "q_rate", "prompt": "What rate limit per IP?"}],
        recent_messages=[],
        user_content="Add rate limiting to login",
        clean_query="Add rate limiting to login",
        effort="medium",
    )
    all_sys_text = "\n".join(str(m.content) for m in msgs)
    assert '<board_memory board="Auth Architecture">' in all_sys_text
    assert "Offline decision: keep sessions stateless on Cloud Run." in all_sys_text
    assert "15m JWTs with Redis refresh rotation" in all_sys_text
    assert "Stripe webhook idempotency" in all_sys_text
    assert "What rate limit per IP?" in all_sys_text

    fallback = synthesize_board_memory_fallback(
        {**active_board, "memory_summary": ""},
        user_query="Design auth token refresh",
        diagram_summary="Added API Gateway and Redis refresh store",
        existing_memory="",
    )
    assert "Auth Architecture" in fallback
    assert "Added API Gateway and Redis refresh store" in fallback
    assert "API Gateway" in fallback


def test_open_questions_queue_accumulates_deduplicates_and_resolves_individually():
    from src.kc.modules.canvas.schemas import CanvasActionRequest
    from src.kc.modules.canvas.service import merge_open_questions

    q1 = {"id": "q_db", "prompt": "Which database should store sessions?", "options": []}
    q2 = {"id": "q_auth", "prompt": "Should SSO be in MVP?", "options": []}
    q3 = {"id": "q_cache", "prompt": "What cache TTL for tokens?", "options": []}

    # Turn 1 adds q1 & q2
    queue = merge_open_questions([], [q1, q2], board_uuid="b-1", board_title="Auth Flow", message_uuid="m-1")
    assert [q["id"] for q in queue] == ["q_db", "q_auth"]
    assert queue[0]["board_title"] == "Auth Flow"

    # Turn 2 user keeps chatting without answering q1/q2; agent adds q3 & repeats q2
    queue = merge_open_questions(queue, [q2, q3], board_uuid="b-2", board_title="Cache", message_uuid="m-2")
    assert [q["id"] for q in queue] == ["q_db", "q_auth", "q_cache"]

    # Turn 3 user answers ONLY q1 via the Questions pane -> q2 & q3 stay open
    queue = merge_open_questions(
        queue,
        [],
        answered_ids=["q_db"],
        query_text="- **Which database should store sessions?** → Postgres",
    )
    assert [q["id"] for q in queue] == ["q_auth", "q_cache"]

    # Single-question dismiss schema accepts question_ids
    act = CanvasActionRequest(action="dismiss_questions", question_ids=["q_auth"])
    assert act.question_ids == ["q_auth"]
