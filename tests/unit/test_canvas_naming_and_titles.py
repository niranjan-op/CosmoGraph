"""Unit tests for Canvas session/chat renaming, unified canvas conversations hub, and per-chat small-LLM titling."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from src.kc.modules.canvas import agent as canvas_agent
from src.kc.modules.canvas import service as canvas_service
from src.kc.modules.chat import titles
from tests.unit.fakes import ScriptedChatModel


def test_is_default_conversation_title_recognizes_canvas_placeholders_only():
    assert titles.is_default_conversation_title("New Canvas Idea") is True
    assert titles.is_default_conversation_title("Discovery Canvas — Notes App") is True
    assert titles.is_default_conversation_title("User Journey — Chat 4") is True
    assert titles.is_default_conversation_title("Canvas Chat 2") is True
    assert titles.is_default_conversation_title("New Canvas Idea (cont.)") is True

    # Custom user-renamed titles must never be overwritten automatically
    assert titles.is_default_conversation_title("Offline Notes Sync") is False
    assert titles.is_default_conversation_title("Checkout Redesign") is False
    assert titles.is_default_conversation_title("Auth Token Refresh") is False


class _FakeMappings:
    def __init__(self, rows: list[dict[str, Any]]):
        self._rows = rows

    def first(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def one(self) -> dict[str, Any]:
        return self._rows[0]

    def all(self) -> list[dict[str, Any]]:
        return list(self._rows)


class _FakeResult:
    def __init__(self, rows: list[dict[str, Any]] | None = None):
        self._rows = rows or []

    def mappings(self) -> _FakeMappings:
        return _FakeMappings(self._rows)

    def scalar_one_or_none(self) -> Any:
        if not self._rows:
            return None
        return next(iter(self._rows[0].values()))


@pytest.mark.asyncio
async def test_rename_canvas_session_updates_state_json_and_enforces_visibility():
    proj_id = str(uuid.uuid4())
    sess_id = str(uuid.uuid4())
    owner_id = str(uuid.uuid4())
    other_id = str(uuid.uuid4())
    now = datetime.now(UTC)

    class _RenameSession:
        def __init__(self, visibility: str = "shared"):
            self.visibility = visibility
            self.executed: list[tuple[str, dict[str, Any]]] = []
            self.committed = False

        async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _FakeResult:
            sql = str(stmt)
            p = dict(params or {})
            self.executed.append((sql, p))
            if "FROM canvas_sessions cs" in sql:
                return _FakeResult([{"session_uuid": sess_id, "visibility": self.visibility, "created_by": owner_id}])
            if "UPDATE canvas_sessions" in sql:
                return _FakeResult([{"session_uuid": sess_id, "project_uuid": proj_id, "updated_at": now}])
            return _FakeResult([])

        async def commit(self) -> None:
            self.committed = True

    ok_sess = _RenameSession(visibility="shared")
    res = await canvas_service.rename_canvas_session(
        ok_sess,  # type: ignore[arg-type]
        project_uuid=proj_id,
        session_uuid=sess_id,
        user_uuid=owner_id,
        title="  Notes App Architecture  ",
    )
    assert res["title"] == "Notes App Architecture"
    assert res["session_uuid"] == sess_id
    assert ok_sess.committed is True
    assert any("jsonb_set" in sql and p.get("t") == "Notes App Architecture" for sql, p in ok_sess.executed)

    priv_sess = _RenameSession(visibility="private")
    with pytest.raises(PermissionError):
        await canvas_service.rename_canvas_session(
            priv_sess,  # type: ignore[arg-type]
            project_uuid=proj_id,
            session_uuid=sess_id,
            user_uuid=other_id,
            title="Hacked Name",
        )


@pytest.mark.asyncio
async def test_list_all_canvas_conversations_groups_threads_by_canvas_session():
    user_id = str(uuid.uuid4())
    proj_id = str(uuid.uuid4())
    sess_a = str(uuid.uuid4())
    sess_b = str(uuid.uuid4())
    c1, c2, c3 = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    b1 = str(uuid.uuid4())
    now = datetime.now(UTC)

    rows = [
        {
            "convo_uuid": c1,
            "project_uuid": proj_id,
            "project_name": "Notes App",
            "project_role": "owner",
            "session_uuid": sess_a,
            "primary_convo_uuid": c1,
            "session_title": "Core Architecture",
            "board_uuid": b1,
            "board_title": "User Journey",
            "board_diagram_kind": "flowchart",
            "board_count": 2,
            "title": "Offline Sync Flow",
            "visibility": "shared",
            "is_primary": True,
            "message_count": 6,
            "has_active_turn": False,
            "last_message_preview": "Use IndexedDB with an outbox queue.",
            "created_at": now,
            "updated_at": now,
        },
        {
            "convo_uuid": c2,
            "project_uuid": proj_id,
            "project_name": "Notes App",
            "project_role": "owner",
            "session_uuid": sess_a,
            "primary_convo_uuid": c1,
            "session_title": "Core Architecture",
            "board_uuid": None,
            "board_title": None,
            "board_diagram_kind": None,
            "board_count": 2,
            "title": "Auth Token Refresh",
            "visibility": "shared",
            "is_primary": False,
            "message_count": 4,
            "has_active_turn": False,
            "last_message_preview": "Rotate refresh tokens on every wake.",
            "created_at": now,
            "updated_at": now,
        },
        {
            "convo_uuid": c3,
            "project_uuid": proj_id,
            "project_name": "Notes App",
            "project_role": "owner",
            "session_uuid": sess_b,
            "primary_convo_uuid": c3,
            "session_title": "Mobile UX Canvas",
            "board_uuid": None,
            "board_title": None,
            "board_diagram_kind": None,
            "board_count": 1,
            "title": "Quick Capture Gesture",
            "visibility": "private",
            "is_primary": True,
            "message_count": 2,
            "has_active_turn": True,
            "last_message_preview": "Swipe down from home screen.",
            "created_at": now,
            "updated_at": now,
        },
    ]

    class _ListSession:
        async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _FakeResult:
            return _FakeResult(rows)

    res = await canvas_service.list_all_canvas_conversations(
        _ListSession(),  # type: ignore[arg-type]
        user_uuid=user_id,
        project_uuid=proj_id,
    )
    assert res["total"] == 3
    assert len(res["sessions"]) == 2
    sess_by_id = {s["session_uuid"]: s for s in res["sessions"]}
    assert sess_by_id[sess_a]["title"] == "Core Architecture"
    assert sess_by_id[sess_a]["thread_count"] == 2
    assert sess_by_id[sess_a]["message_count"] == 10
    assert sess_by_id[sess_b]["title"] == "Mobile UX Canvas"
    assert sess_by_id[sess_b]["thread_count"] == 1


@pytest.mark.asyncio
async def test_canvas_turn_auto_titles_thread_separately_and_preserves_session_title(monkeypatch):
    proj_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    sess_id = str(uuid.uuid4())
    convo_id = str(uuid.uuid4())
    board_id = str(uuid.uuid4())

    fake_sess_payload = {
        "session_uuid": sess_id,
        "project_uuid": proj_id,
        "project_name": "Notes App",
        "convo_uuid": convo_id,
        "session_title": "Notes App Canvas",
        "conversation_title": "User Journey — Chat 4",
        "phase": "inception",
        "active_board_uuid": board_id,
        "state": {"features": [], "cards": [], "pending_questions": [], "phase_ready": False, "vault_ready": False},
        "boards": [
            {
                "board_uuid": board_id,
                "session_uuid": sess_id,
                "project_uuid": proj_id,
                "phase": "inception",
                "title": "User Journey",
                "diagram_kind": "flowchart",
                "ordinal": 0,
                "scene_json": {"elements": [], "appState": {}},
                "semantic_index_json": {"nodes": [], "edges": [], "frames": [], "direction": "LR", "mermaid": ""},
                "revision": 1,
            }
        ],
        "messages": [],
        "window": {"summary": None, "compacted_message_count": 0, "message_count": 0, "max_messages": 200, "window_full": False},
        "graph_node_count": 0,
        "doc_count": 0,
    }

    async def _fake_get_session(*_a: Any, **_k: Any) -> dict[str, Any]:
        return fake_sess_payload

    async def _fake_ws_ctx(*_a: Any, **_k: Any) -> tuple[list[str], str, dict[str, Any], list[dict[str, Any]]]:
        return ([], "", {}, [])

    async def _fake_graph_summary(*_a: Any, **_k: Any) -> str:
        return ""

    async def _fake_mini_research(*_a: Any, **_k: Any) -> dict[str, Any]:
        return {"brief": "", "sources": [], "failed_urls": [], "metrics": {"llm_calls": 0, "tool_calls_used": 0}}

    async def _fake_retrieval(*_a: Any, **_k: Any) -> dict[str, Any]:
        return {"brief": "", "chunks": [], "visited_resources": [], "metrics": {"llm_calls": 0, "tool_calls_used": 0}}

    monkeypatch.setattr(canvas_agent, "get_or_create_canvas_session", _fake_get_session)
    monkeypatch.setattr(canvas_agent, "load_canvas_workspace_context", _fake_ws_ctx)
    monkeypatch.setattr(canvas_agent, "load_project_graph_summary", _fake_graph_summary)
    monkeypatch.setattr(canvas_agent, "run_canvas_mini_research", _fake_mini_research)
    monkeypatch.setattr(canvas_agent, "run_canvas_retrieval_tools", _fake_retrieval)

    main_llm = ScriptedChatModel(
        responses=[
            AIMessage(
                content=(
                    '{"reply": "Here is how your offline sync works.", '
                    '"diagram": null, "cards": [], "questions": [], '
                    '"dossier_update": null, "graph_updates": {"nodes": [], "edges": []}}'
                )
            )
        ]
    )
    title_llm = ScriptedChatModel(responses=[AIMessage(content="Offline Sync Strategy")])

    executed_sql: list[tuple[str, dict[str, Any]]] = []

    class _TurnSession:
        async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _FakeResult:
            sql = str(stmt)
            p = dict(params or {})
            executed_sql.append((sql, p))
            return _FakeResult([])

        async def commit(self) -> None:
            return None

    done = await canvas_agent.run_canvas_turn(
        session=_TurnSession(),  # type: ignore[arg-type]
        project_uuid=proj_id,
        user_uuid=user_id,
        query="How should we design offline sync conflict resolution for Notes App?",
        chat_model_override=main_llm,
        title_model_override=title_llm,
        consume_quota=False,
        defer_post_turn_work=False,
    )

    assert done["generated_title"] == "Offline Sync Strategy"
    assert done["conversation_title"] == "Offline Sync Strategy"
    assert done["state"]["session_title"] == "Notes App Canvas"
    assert any(
        "UPDATE conversations" in sql and p.get("t") == "Offline Sync Strategy" and p.get("c") == convo_id
        for sql, p in executed_sql
    )


@pytest.mark.asyncio
async def test_blank_chats_filtered_in_canvas_and_workspace_listings():
    from src.kc.modules.chat.conversations import list_conversations

    seen_sql: list[str] = []

    class _CaptureSqlSession:
        async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _FakeResult:
            seen_sql.append(str(stmt))
            return _FakeResult([])

    await canvas_service.list_all_canvas_conversations(
        _CaptureSqlSession(),  # type: ignore[arg-type]
        user_uuid=str(uuid.uuid4()),
    )
    await list_conversations(
        _CaptureSqlSession(),  # type: ignore[arg-type]
        project_uuid=str(uuid.uuid4()),
        user_uuid=str(uuid.uuid4()),
    )

    assert len(seen_sql) == 2
    assert "EXISTS (SELECT 1 FROM messages" in seen_sql[0]
    assert "EXISTS (SELECT 1 FROM messages" in seen_sql[1]


@pytest.mark.asyncio
async def test_canvas_stream_503_on_vision_strips_image_and_fails_over_to_lightning(monkeypatch):
    import httpx
    import openai
    from langchain_openai import ChatOpenAI
    from pydantic import SecretStr

    from src.kc.modules.canvas import turn_engine
    from src.kc.modules.canvas.dossier import AgileDiscoveryDossier

    async def _noop_consume(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(turn_engine, "consume_global_resource", _noop_consume)

    seen_calls: list[tuple[str, Any]] = []

    async def _fake_astream(self: Any, messages: Any, _config: Any = None, **_kwargs: Any):
        seen_calls.append((self.model_name, messages))
        if len(seen_calls) == 1:
            req = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
            resp = httpx.Response(503, request=req, text='{"error":{"message":"content safety screening is temporarily unavailable"}}')
            raise openai.InternalServerError(
                "Error code: 503 - Provider returned error",
                response=resp,  # type: ignore[arg-type]
                body=None,
            )
        yield AIMessage(content='{"reply": "Recovered on lightning text-only.", "diagram": null, "cards": [], "questions": []}')

    monkeypatch.setattr(ChatOpenAI, "astream", _fake_astream)

    # Also ensure RunnableBinding.astream delegates through to ChatOpenAI.astream cleanly
    cm = ChatOpenAI(
        model="nvidia/nemotron-3.5-super-vl:free",
        api_key=SecretStr("sk-test-fake"),
        base_url="https://openrouter.ai/api/v1",
        max_retries=0,
    )

    emitted: list[str] = []

    async def _on_delta(d: str) -> None:
        emitted.append(d)

    out, _, _, _ = await turn_engine.run_single_pass_discovery_llm(
        session=None,  # type: ignore[arg-type]
        chat_model=cm,
        phase="inception",
        project_name="Notes App",
        boards=[],
        active_board=None,
        dossier=AgileDiscoveryDossier(),
        digest=None,
        recent_messages=[],
        user_content=[
            {"type": "text", "text": "Update me on our Notes App."},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
        ],
        clean_query="Update me on our Notes App.",
        effort="medium",
        on_reply_delta=_on_delta,
    )

    assert len(seen_calls) == 2
    assert seen_calls[0][0] == "nvidia/nemotron-3.5-super-vl:free"
    assert seen_calls[1][0] == "nvidia/nemotron-3.5-lightning:free"
    # Second call must have stripped the image_url part
    retry_msgs = seen_calls[1][1]
    assert all(
        not (
            isinstance(getattr(m, "content", None), list)
            and any(isinstance(p, dict) and p.get("type") == "image_url" for p in m.content)
        )
        for m in retry_msgs
    )
    assert "Recovered on lightning text-only." in out.reply

