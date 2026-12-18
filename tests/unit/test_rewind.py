"""Unit tests for conversation rewind, canvas rewind (with board-edit rollback), and RBAC."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from main import app
from src.kc.core.auth import get_current_user
from src.kc.core.db import get_session
from src.kc.modules.canvas.service import (
    rewind_canvas_turn,
    strip_internal_canvas_state,
)
from src.kc.modules.chat.conversations import rewind_conversation_messages


class _Mappings:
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

    def mappings(self) -> _Mappings:
        return _Mappings(self._rows)

    def scalar_one_or_none(self) -> Any:
        return self._scalar


class _ScriptedSession:
    def __init__(self, results: list[_FakeResult]) -> None:
        self._results = list(results)
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.committed = False

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _FakeResult:
        self.calls.append((str(stmt), dict(params or {})))
        if not self._results:
            return _FakeResult()
        return self._results.pop(0)

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        pass


@pytest.mark.asyncio
async def test_rewind_conversation_deletes_same_timestamp_human_and_ai_pair_and_later_turns():
    p_id = str(uuid.uuid4())
    c_id = str(uuid.uuid4())
    u_id = str(uuid.uuid4())
    t1 = datetime(2026, 4, 1, 10, 0, tzinfo=UTC)
    t2 = t1 + timedelta(minutes=1)
    m1_h, m1_a = str(uuid.uuid4()), str(uuid.uuid4())
    m2_h, m2_a = str(uuid.uuid4()), str(uuid.uuid4())

    session = _ScriptedSession(
        [
            # get_accessible_conversation
            _FakeResult(
                rows=[
                    {
                        "convo_uuid": c_id,
                        "project_uuid": p_id,
                        "created_by": u_id,
                        "title": "Architecture Chat",
                        "visibility": "shared",
                        "kind": "normal",
                        "compacted_through_created_at": t2,
                    }
                ]
            ),
            # SELECT messages ORDER BY created_at, human-before-ai
            _FakeResult(
                rows=[
                    {"message_uuid": m1_h, "type": "human", "content": "First prompt", "created_at": t1},
                    {"message_uuid": m1_a, "type": "ai", "content": "First reply", "created_at": t1},
                    {"message_uuid": m2_h, "type": "human", "content": "Second prompt", "created_at": t2},
                    {"message_uuid": m2_a, "type": "ai", "content": "Second reply", "created_at": t2},
                ]
            ),
            _FakeResult(),  # DELETE FROM message_sources
            _FakeResult(),  # DELETE FROM messages
            _FakeResult(),  # UPDATE conversations (clears compaction watermark)
        ]
    )

    res = await rewind_conversation_messages(
        session,  # type: ignore[arg-type]
        project_uuid=p_id,
        convo_uuid=c_id,
        user_uuid=u_id,
        message_uuid=m2_h,
        include_target=True,
    )

    assert res["deleted_count"] == 2
    assert res["deleted_message_uuids"] == [m2_h, m2_a]
    assert res["restored_prompt"] == "Second prompt"
    assert res["remaining_count"] == 2
    # Compaction watermark should be cleared because target_ts <= compacted_through_created_at
    assert any("compacted_through_created_at = NULL" in sql for sql, _ in session.calls)


@pytest.mark.asyncio
async def test_rewind_canvas_turn_restores_board_edits_and_deletes_later_boards():
    p_id = str(uuid.uuid4())
    s_id = str(uuid.uuid4())
    c_id = str(uuid.uuid4())
    u_id = str(uuid.uuid4())
    b1 = str(uuid.uuid4())
    b2_new = str(uuid.uuid4())
    m1_h = str(uuid.uuid4())
    m1_a = str(uuid.uuid4())

    checkpoint = {
        "human_message_uuid": m1_h,
        "convo_uuid": c_id,
        "created_at": "2026-04-01T10:00:00+00:00",
        "phase": "inception",
        "active_board_uuid": b1,
        "board_uuids": [b1],
        "boards": {
            b1: {
                "phase": "inception",
                "title": "User Journey",
                "diagram_kind": "flowchart",
                "semantic_index_json": {"direction": "LR", "frames": [], "nodes": [{"id": "n1", "label": "Start"}], "edges": []},
                "scene_json": {"elements": [{"id": "el1"}], "appState": {}},
                "memory_summary": "Initial memory",
                "user_memory_notes": "Pinned note",
            }
        },
        "state_snapshot": {
            "phase_ready": False,
            "vault_ready": False,
            "features": [{"id": "f1", "title": "Auth", "status": "open"}],
            "cards": [],
            "pending_questions": [],
        },
    }

    before_session = {
        "session_uuid": s_id,
        "project_uuid": p_id,
        "convo_uuid": c_id,
        "phase": "system_design",
        "active_board_uuid": b2_new,
        "boards": [
            {"board_uuid": b1, "phase": "inception", "title": "User Journey (mutated)"},
            {"board_uuid": b2_new, "phase": "system_design", "title": "Extra Board"},
        ],
        "state": {
            "features": [{"id": "f1", "title": "Auth", "status": "agreed"}, {"id": "f2", "title": "Billing", "status": "open"}],
            "cards": [{"card_id": "c1"}],
            "pending_questions": [],
            "turn_checkpoints": [checkpoint],
            "checkpoint_message_uuids": [m1_h],
        },
        "messages": [
            {"message_uuid": m1_h, "type": "human", "content": "Add billing board"},
            {"message_uuid": m1_a, "type": "ai", "content": "Added billing board"},
        ],
    }

    after_session = {
        **before_session,
        "phase": "inception",
        "active_board_uuid": b1,
        "boards": [{"board_uuid": b1, "phase": "inception", "title": "User Journey"}],
        "state": {
            "features": [{"id": "f1", "title": "Auth", "status": "open"}],
            "cards": [],
            "pending_questions": [],
            "turn_checkpoints": [],
            "checkpoint_message_uuids": [],
        },
        "messages": [],
    }

    session = _ScriptedSession([_FakeResult(), _FakeResult(), _FakeResult()])
    with (
        patch(
            "src.kc.modules.canvas.service.get_or_create_canvas_session",
            AsyncMock(side_effect=[before_session, after_session]),
        ),
        patch(
            "src.kc.modules.chat.conversations.rewind_conversation_messages",
            AsyncMock(
                return_value={
                    "convo_uuid": c_id,
                    "deleted_count": 2,
                    "deleted_message_uuids": [m1_h, m1_a],
                    "restored_prompt": "Add billing board",
                    "remaining_count": 0,
                }
            ),
        ),
        patch("src.kc.modules.canvas.service.invalidate_project_cache"),
    ):
        res = await rewind_canvas_turn(
            session,  # type: ignore[arg-type]
            project_uuid=p_id,
            user_uuid=u_id,
            message_uuid=m1_h,
            session_uuid=s_id,
            convo_uuid=c_id,
        )

    assert res["board_edits_reverted"] is True
    assert res["deleted_count"] == 2
    assert res["restored_prompt"] == "Add billing board"
    assert "turn_checkpoints" not in res["session"]["state"]
    assert session.committed is True
    sqls = [sql for sql, _ in session.calls]
    assert any("UPDATE canvas_boards" in s for s in sqls)
    assert any("UPDATE canvas_sessions" in s for s in sqls)
    assert any("DELETE FROM canvas_boards" in s for s in sqls)


def test_strip_internal_canvas_state_removes_turn_checkpoints_only():
    payload = {
        "session_uuid": "s1",
        "state": {
            "features": [],
            "checkpoint_message_uuids": ["m1"],
            "turn_checkpoints": [{"human_message_uuid": "m1", "boards": {}}],
        },
    }
    cleaned = strip_internal_canvas_state(payload)
    assert "turn_checkpoints" not in cleaned["state"]
    assert cleaned["state"]["checkpoint_message_uuids"] == ["m1"]
    # Original payload is not mutated
    assert "turn_checkpoints" in payload["state"]


def test_rewind_routes_forbid_read_only_viewer():
    uid = uuid.uuid4()
    pid = uuid.uuid4()
    cid = uuid.uuid4()
    mid = uuid.uuid4()
    fake_user = {
        "user_uuid": uid,
        "firebase_uid": "fb_viewer_rewind",
        "email": "viewer@example.com",
        "display_name": "Viewer",
    }

    # _ensure_member queries project_members role -> returns 'view'
    viewer_session = _ScriptedSession([_FakeResult(scalar="view"), _FakeResult(scalar="view")])

    async def _override_session():
        yield viewer_session

    app.dependency_overrides[get_current_user] = lambda: fake_user
    app.dependency_overrides[get_session] = _override_session
    try:
        client = TestClient(app)
        r1 = client.post(
            f"/projects/{pid}/conversations/{cid}/rewind",
            json={"message_uuid": str(mid)},
        )
        assert r1.status_code == 403
        r2 = client.post(
            f"/projects/{pid}/canvas/rewind",
            json={"message_uuid": str(mid), "convo_uuid": str(cid)},
        )
        assert r2.status_code == 403
    finally:
        app.dependency_overrides.clear()
