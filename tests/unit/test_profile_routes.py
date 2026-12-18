"""Unit tests for /auth/me enrichment and /me/profile display-name synchronization."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app
from src.kc.core.auth import get_current_user
from src.kc.core.db import get_session


class _Mappings:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def one(self) -> dict[str, Any]:
        return self._rows[0]

    def first(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None


class _FakeResult:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self._rows = rows or []

    def mappings(self) -> _Mappings:
        return _Mappings(self._rows)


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


def test_auth_me_returns_plan_and_created_at():
    uid = uuid.uuid4()
    created_at = datetime(2026, 2, 14, 9, 30, tzinfo=UTC)
    fake_user = {
        "user_uuid": uid,
        "firebase_uid": "fb_profile_1",
        "email": "ada@example.com",
        "display_name": "Ada Lovelace",
        "plan": "pro",
        "created_at": created_at,
    }
    app.dependency_overrides[get_current_user] = lambda: fake_user
    try:
        client = TestClient(app)
        resp = client.get("/auth/me")
        assert resp.status_code == 200
        body = resp.json()
        assert body["user_uuid"] == str(uid)
        assert body["email"] == "ada@example.com"
        assert body["display_name"] == "Ada Lovelace"
        assert body["plan"] == "pro"
        assert body["created_at"] == created_at.isoformat()
    finally:
        app.dependency_overrides.clear()


def test_put_my_profile_syncs_display_name_and_invalidates_user_cache():
    uid = uuid.uuid4()
    now = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
    fake_user = {
        "user_uuid": uid,
        "firebase_uid": "fb_profile_2",
        "email": "grace@example.com",
        "display_name": "Old Name",
    }
    session = _ScriptedSession(
        [
            _FakeResult(
                rows=[
                    {
                        "name": "Grace Hopper",
                        "profession": "Compiler Architect",
                        "interests": ["compilers"],
                        "expertise": [{"area": "Systems", "level": "expert"}],
                        "updated_at": now,
                    }
                ]
            ),
            _FakeResult(),  # UPDATE users SET display_name = :name
        ]
    )

    async def _override_session():
        yield session

    app.dependency_overrides[get_current_user] = lambda: fake_user
    app.dependency_overrides[get_session] = _override_session
    try:
        with patch("main.invalidate_user_cache") as mock_invalidate:
            client = TestClient(app)
            resp = client.put(
                "/me/profile",
                json={
                    "name": "  Grace Hopper  ",
                    "profession": "Compiler Architect",
                    "interests": ["compilers"],
                    "expertise": [{"area": "Systems", "level": "expert"}],
                },
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["name"] == "Grace Hopper"
            assert session.committed is True
            assert len(session.calls) == 2
            update_sql, update_params = session.calls[1]
            assert "UPDATE users SET display_name = :name" in update_sql
            assert update_params == {"name": "Grace Hopper", "u": str(uid)}
            mock_invalidate.assert_called_once_with(str(uid))
    finally:
        app.dependency_overrides.clear()


def test_put_my_profile_without_name_skips_users_table_update():
    uid = uuid.uuid4()
    now = datetime(2026, 3, 1, 12, 5, tzinfo=UTC)
    fake_user = {
        "user_uuid": uid,
        "firebase_uid": "fb_profile_3",
        "email": "alan@example.com",
        "display_name": "Alan Turing",
    }
    session = _ScriptedSession(
        [
            _FakeResult(
                rows=[
                    {
                        "name": None,
                        "profession": "Mathematician",
                        "interests": ["logic"],
                        "expertise": [],
                        "updated_at": now,
                    }
                ]
            ),
        ]
    )

    async def _override_session():
        yield session

    app.dependency_overrides[get_current_user] = lambda: fake_user
    app.dependency_overrides[get_session] = _override_session
    try:
        with patch("main.invalidate_user_cache") as mock_invalidate:
            client = TestClient(app)
            resp = client.put(
                "/me/profile",
                json={
                    "name": "   ",
                    "profession": "Mathematician",
                    "interests": ["logic"],
                    "expertise": [],
                },
            )
            assert resp.status_code == 200
            assert session.committed is True
            assert len(session.calls) == 1
            mock_invalidate.assert_not_called()
    finally:
        app.dependency_overrides.clear()
