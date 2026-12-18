"""Unit tests for project sharing, invite lifecycle, RBAC enforcement, and notifier pipeline."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from main import app
from src.kc.core.auth import get_current_user, get_optional_current_user
from src.kc.core.cache import clear_all_caches
from src.kc.core.db import get_session
from src.kc.modules.sharing import (
    DeliveryResult,
    InviteEmailPayload,
    NoopInviteNotifier,
    ResendInviteNotifier,
    SharingBadRequestError,
    SharingConflictError,
    SharingForbiddenError,
    SharingGoneError,
    accept_invite,
    build_invite_url,
    create_invite,
    decline_invite,
    generate_invite_token,
    get_invite_preview_by_token,
    hash_invite_token,
    leave_project,
    remove_member,
    require_role,
    resend_invite,
    revoke_invite,
    role_satisfies,
    transfer_ownership,
    update_member_role,
)


class _Mappings:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def all(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def one(self) -> dict[str, Any]:
        return self._rows[0]

    def one_or_none(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def first(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None


class _FakeResult:
    def __init__(self, *, rows: list[dict[str, Any]] | None = None, scalar: Any = None) -> None:
        self._rows = rows or []
        self._scalar = scalar

    def mappings(self) -> _Mappings:
        return _Mappings(self._rows)

    def scalar_one(self) -> Any:
        return self._scalar

    def scalar_one_or_none(self) -> Any:
        return self._scalar


class _ScriptedSession:
    """Minimal async DB session double that replays scripted results and records executed SQL."""

    def __init__(self, results: list[_FakeResult]) -> None:
        self._results = list(results)
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.committed = False
        self.rolled_back = False

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _FakeResult:
        self.calls.append((str(stmt), dict(params or {})))
        if not self._results:
            return _FakeResult()
        return self._results.pop(0)

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        self.rolled_back = True


def test_role_hierarchy_and_token_hashing():
    assert role_satisfies("owner", "owner") is True
    assert role_satisfies("owner", "edit") is True
    assert role_satisfies("owner", "view") is True
    assert role_satisfies("edit", "owner") is False
    assert role_satisfies("edit", "edit") is True
    assert role_satisfies("edit", "view") is True
    assert role_satisfies("view", "owner") is False
    assert role_satisfies("view", "edit") is False
    assert role_satisfies("view", "view") is True

    raw, digest = generate_invite_token()
    assert len(raw) >= 32
    assert digest == hash_invite_token(raw)
    assert digest != raw
    assert build_invite_url(raw, origin="https://app.example.com/") == f"https://app.example.com/invites/{raw}"


@pytest.mark.asyncio
async def test_require_role_enforces_three_tiers():
    clear_all_caches()
    proj_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())

    sess_view = _ScriptedSession([_FakeResult(scalar="view")])
    assert await require_role(sess_view, project_uuid=proj_id, user_uuid=user_id, min_role="view") == "view"  # type: ignore[arg-type]

    sess_view_deny = _ScriptedSession([_FakeResult(scalar="view")])
    with pytest.raises(PermissionError, match="read-only"):
        await require_role(sess_view_deny, project_uuid=proj_id, user_uuid=user_id, min_role="edit")  # type: ignore[arg-type]

    sess_edit_deny = _ScriptedSession([_FakeResult(scalar="edit")])
    with pytest.raises(PermissionError, match="project owner"):
        await require_role(sess_edit_deny, project_uuid=proj_id, user_uuid=user_id, min_role="owner")  # type: ignore[arg-type]

    sess_owner = _ScriptedSession([_FakeResult(scalar="owner")])
    assert await require_role(sess_owner, project_uuid=proj_id, user_uuid=user_id, min_role="owner") == "owner"  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_create_invite_stores_hashed_token_returns_url_and_blocks_dupes_and_capacity():
    proj_id = str(uuid.uuid4())
    inviter = {
        "user_uuid": str(uuid.uuid4()),
        "email": "owner@example.com",
        "display_name": "Owner",
    }
    now = datetime.now(UTC)

    # Self-invite rejected
    with pytest.raises(SharingBadRequestError, match="already a member"):
        await create_invite(
            _ScriptedSession([]),  # type: ignore[arg-type]
            project_uuid=proj_id,
            inviter_user=inviter,
            email="OWNER@example.com",
            role="edit",
        )

    # Already an active member rejected (409)
    sess_existing = _ScriptedSession(
        [
            _FakeResult(rows=[{"project_uuid": proj_id, "name": "Atlas", "max_members": 4}]),
            _FakeResult(scalar=str(uuid.uuid4())),
        ]
    )
    with pytest.raises(SharingConflictError, match="already a member"):
        await create_invite(
            sess_existing,  # type: ignore[arg-type]
            project_uuid=proj_id,
            inviter_user=inviter,
            email="alice@example.com",
            role="edit",
        )

    # Seat limit reached rejected (400)
    sess_full = _ScriptedSession(
        [
            _FakeResult(rows=[{"project_uuid": proj_id, "name": "Atlas", "max_members": 2}]),
            _FakeResult(scalar=None),
            _FakeResult(),
            _FakeResult(scalar=1),
            _FakeResult(rows=[{"invite_uuid": str(uuid.uuid4()), "email": "bob@example.com"}]),
        ]
    )
    with pytest.raises(SharingBadRequestError, match="limit reached"):
        await create_invite(
            sess_full,  # type: ignore[arg-type]
            project_uuid=proj_id,
            inviter_user=inviter,
            email="alice@example.com",
            role="view",
        )

    # Happy path: hashes token, returns raw invite_url + skipped delivery from NoopInviteNotifier
    inv_id = str(uuid.uuid4())
    sess_ok = _ScriptedSession(
        [
            _FakeResult(rows=[{"project_uuid": proj_id, "name": "Atlas", "max_members": 4}]),
            _FakeResult(scalar=None),
            _FakeResult(),
            _FakeResult(scalar=1),
            _FakeResult(rows=[]),
            _FakeResult(
                rows=[
                    {
                        "invite_uuid": inv_id,
                        "project_uuid": proj_id,
                        "email": "alice@example.com",
                        "role": "view",
                        "invited_by": inviter["user_uuid"],
                        "expires_at": now + timedelta(days=7),
                        "accepted_at": None,
                        "declined_at": None,
                        "revoked_at": None,
                        "last_sent_at": now,
                        "created_at": now,
                    }
                ]
            ),
        ]
    )
    created = await create_invite(
        sess_ok,  # type: ignore[arg-type]
        project_uuid=proj_id,
        inviter_user=inviter,
        email="Alice@Example.com",
        role="view",
        app_origin="https://app.cosmograph.dev",
        notifier=NoopInviteNotifier(),
    )
    assert created["invite_uuid"] == inv_id
    assert created["email"] == "alice@example.com"
    assert created["role"] == "view"
    assert created["invite_url"].startswith("https://app.cosmograph.dev/invites/")
    assert created["delivery"]["status"] == "skipped"
    # Verify raw token was hashed before persisting in INSERT params
    raw_token = created["invite_url"].rsplit("/", 1)[-1]
    insert_params = sess_ok.calls[-1][1]
    assert insert_params["th"] == hash_invite_token(raw_token)
    assert insert_params["th"] != raw_token
    assert sess_ok.committed is True


@pytest.mark.asyncio
async def test_accept_and_decline_invite_enforce_email_binding_and_lifecycle():
    proj_id = str(uuid.uuid4())
    inv_id = str(uuid.uuid4())
    now = datetime.now(UTC)
    pending_row = {
        "invite_uuid": inv_id,
        "project_uuid": proj_id,
        "email": "alice@example.com",
        "role": "edit",
        "invited_by": str(uuid.uuid4()),
        "expires_at": now + timedelta(days=3),
        "accepted_at": None,
        "declined_at": None,
        "revoked_at": None,
        "project_name": "Atlas",
        "max_members": 4,
        "project_deleted_at": None,
    }

    # Wrong signed-in email -> 403 Forbidden
    wrong_user = {"user_uuid": str(uuid.uuid4()), "email": "mallory@example.com"}
    with pytest.raises(SharingForbiddenError, match="different email"):
        await accept_invite(
            _ScriptedSession([_FakeResult(rows=[pending_row])]),  # type: ignore[arg-type]
            user=wrong_user,
            raw_token="secret-token",
        )

    # Expired invite -> 410 Gone
    alice = {"user_uuid": str(uuid.uuid4()), "email": "alice@example.com"}
    expired_row = {**pending_row, "expires_at": now - timedelta(hours=1)}
    sess_exp = _ScriptedSession(
        [
            _FakeResult(rows=[expired_row]),
            _FakeResult(rows=[{"project_uuid": proj_id, "name": "Atlas", "max_members": 4}]),
            _FakeResult(scalar=None),
        ]
    )
    with pytest.raises(SharingGoneError, match="expired"):
        await accept_invite(sess_exp, user=alice, invite_uuid=inv_id)  # type: ignore[arg-type]

    # Valid accept -> inserts project_members and marks accepted_at
    sess_ok = _ScriptedSession(
        [
            _FakeResult(rows=[pending_row]),
            _FakeResult(rows=[{"project_uuid": proj_id, "name": "Atlas", "max_members": 4}]),
            _FakeResult(scalar=None),
            _FakeResult(scalar=1),
            _FakeResult(),
            _FakeResult(),
        ]
    )
    res = await accept_invite(sess_ok, user=alice, invite_uuid=inv_id)  # type: ignore[arg-type]
    assert res == {
        "accepted": True,
        "already_member": False,
        "project_uuid": proj_id,
        "project_name": "Atlas",
        "role": "edit",
    }
    assert any("INSERT INTO project_members" in sql for sql, _ in sess_ok.calls)
    assert any("SET accepted_at = now()" in sql for sql, _ in sess_ok.calls)
    assert sess_ok.committed is True

    # Decline by matching user marks declined_at
    sess_decline = _ScriptedSession([_FakeResult(rows=[pending_row]), _FakeResult()])
    declined = await decline_invite(sess_decline, user=alice, invite_uuid=inv_id)  # type: ignore[arg-type]
    assert declined == {"declined": True, "invite_uuid": inv_id}
    assert sess_decline.committed is True


@pytest.mark.asyncio
async def test_invite_preview_masks_email_for_unauthenticated_and_checks_match_when_signed_in():
    proj_id = str(uuid.uuid4())
    inv_id = str(uuid.uuid4())
    now = datetime.now(UTC)
    row = {
        "invite_uuid": inv_id,
        "project_uuid": proj_id,
        "email": "alice@example.com",
        "role": "view",
        "invited_by": str(uuid.uuid4()),
        "expires_at": now + timedelta(days=5),
        "accepted_at": None,
        "declined_at": None,
        "revoked_at": None,
        "last_sent_at": now,
        "created_at": now,
        "project_name": "Atlas",
        "project_description": "Shared research",
        "project_deleted_at": None,
        "inviter_name": "Niranjan",
        "inviter_email": "owner@example.com",
    }

    anon_preview = await get_invite_preview_by_token(
        _ScriptedSession([_FakeResult(rows=[row])]),  # type: ignore[arg-type]
        raw_token="tok-123",
        current_user=None,
    )
    assert anon_preview["invited_email_masked"] == "al***@example.com"
    assert "invited_email" not in anon_preview
    assert anon_preview["status"] == "pending"

    signed_in_preview = await get_invite_preview_by_token(
        _ScriptedSession([_FakeResult(rows=[row]), _FakeResult(scalar=None)]),  # type: ignore[arg-type]
        raw_token="tok-123",
        current_user={"user_uuid": str(uuid.uuid4()), "email": "alice@example.com"},
    )
    assert signed_in_preview["email_matches"] is True
    assert signed_in_preview["already_member"] is False


@pytest.mark.asyncio
async def test_member_role_change_remove_leave_resend_revoke_and_ownership_transfer():
    proj_id = str(uuid.uuid4())
    owner_id = str(uuid.uuid4())
    editor_id = str(uuid.uuid4())
    now = datetime.now(UTC)

    # Update member role: blocks modifying owner, allows edit -> view
    sess_owner_role = _ScriptedSession(
        [_FakeResult(rows=[{"user_uuid": owner_id, "role": "owner", "email": "o@x.com", "display_name": "O"}])]
    )
    with pytest.raises(SharingBadRequestError, match="Transfer ownership"):
        await update_member_role(
            sess_owner_role,  # type: ignore[arg-type]
            project_uuid=proj_id,
            target_user_uuid=owner_id,
            new_role="view",
        )

    sess_demote = _ScriptedSession(
        [
            _FakeResult(rows=[{"user_uuid": editor_id, "role": "edit", "email": "e@x.com", "display_name": "E"}]),
            _FakeResult(),
        ]
    )
    updated = await update_member_role(
        sess_demote,  # type: ignore[arg-type]
        project_uuid=proj_id,
        target_user_uuid=editor_id,
        new_role="view",
    )
    assert updated["role"] == "view"

    # Owner cannot be removed or leave directly
    with pytest.raises(SharingBadRequestError, match="cannot be removed"):
        await remove_member(
            _ScriptedSession([_FakeResult(scalar="owner")]),  # type: ignore[arg-type]
            project_uuid=proj_id,
            target_user_uuid=owner_id,
        )
    with pytest.raises(SharingBadRequestError, match="cannot leave"):
        await leave_project(
            _ScriptedSession([_FakeResult(scalar="owner")]),  # type: ignore[arg-type]
            project_uuid=proj_id,
            user_uuid=owner_id,
        )

    # Non-owner can leave
    sess_leave = _ScriptedSession([_FakeResult(scalar="view"), _FakeResult()])
    assert (await leave_project(sess_leave, project_uuid=proj_id, user_uuid=editor_id))["left"] is True  # type: ignore[arg-type]

    # Ownership transfer demotes old owner BEFORE promoting new owner (unique partial index safe)
    sess_transfer = _ScriptedSession(
        [
            _FakeResult(
                rows=[
                    {"user_uuid": owner_id, "role": "owner"},
                    {"user_uuid": editor_id, "role": "edit"},
                ]
            ),
            _FakeResult(),
            _FakeResult(),
        ]
    )
    res_t = await transfer_ownership(
        sess_transfer,  # type: ignore[arg-type]
        project_uuid=proj_id,
        current_owner_uuid=owner_id,
        new_owner_uuid=editor_id,
    )
    assert res_t["transferred"] is True
    assert "SET role = 'edit'" in sess_transfer.calls[1][0]
    assert "SET role = 'owner'" in sess_transfer.calls[2][0]

    # Resend rotates token_hash and revoke marks revoked_at
    inv_id = str(uuid.uuid4())
    sess_resend = _ScriptedSession(
        [
            _FakeResult(rows=[{"name": "Atlas"}]),
            _FakeResult(
                rows=[
                    {
                        "invite_uuid": inv_id,
                        "project_uuid": proj_id,
                        "email": "alice@example.com",
                        "role": "edit",
                        "invited_by": owner_id,
                        "expires_at": now + timedelta(days=7),
                        "accepted_at": None,
                        "declined_at": None,
                        "revoked_at": None,
                        "last_sent_at": now,
                        "created_at": now,
                    }
                ]
            ),
        ]
    )
    resent = await resend_invite(
        sess_resend,  # type: ignore[arg-type]
        project_uuid=proj_id,
        invite_uuid=inv_id,
        inviter_user={"user_uuid": owner_id, "email": "owner@example.com", "display_name": "Owner"},
        notifier=NoopInviteNotifier(),
    )
    assert "/invites/" in resent["invite_url"]

    sess_revoke = _ScriptedSession([_FakeResult(scalar=inv_id)])
    revoked = await revoke_invite(sess_revoke, project_uuid=proj_id, invite_uuid=inv_id)  # type: ignore[arg-type]
    assert revoked["revoked"] is True


@pytest.mark.asyncio
async def test_resend_notifier_dispatches_and_degrades_gracefully():
    payload = InviteEmailPayload(
        to_email="alice@example.com",
        project_name="Atlas",
        role="edit",
        inviter_name="Owner",
        inviter_email="owner@example.com",
        invite_url="https://app.example.com/invites/abc",
    )
    notifier = ResendInviteNotifier(api_key="re_test_key", from_email="CosmoGraph <no-reply@example.com>")

    class _Resp:
        def __init__(self, status_code: int, text: str = "ok") -> None:
            self.status_code = status_code
            self.text = text

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.post.return_value = _Resp(200)
    with patch("src.kc.modules.sharing.notifier.httpx.AsyncClient", return_value=mock_client):
        res_ok = await notifier.send_invite(payload)
    assert res_ok == DeliveryResult(provider="resend", status="sent", detail=None)

    mock_client.post.return_value = _Resp(500, "internal error")
    with patch("src.kc.modules.sharing.notifier.httpx.AsyncClient", return_value=mock_client):
        res_fail = await notifier.send_invite(payload)
    assert res_fail.provider == "resend"
    assert res_fail.status == "failed"


def test_fastapi_routes_enforce_strict_three_tier_rbac():
    proj_id = str(uuid.uuid4())
    convo_id = str(uuid.uuid4())
    member_id = str(uuid.uuid4())
    invite_id = str(uuid.uuid4())
    caller = {"user_uuid": str(uuid.uuid4()), "email": "user@example.com", "display_name": "User"}

    def _make_client(role: str) -> TestClient:
        async def _fake_user():
            return caller

        async def _fake_session():
            yield _ScriptedSession([_FakeResult(scalar=role)])

        app.dependency_overrides[get_current_user] = _fake_user
        app.dependency_overrides[get_optional_current_user] = _fake_user
        app.dependency_overrides[get_session] = _fake_session
        return TestClient(app)

    try:
        # 1. Editor is DENIED owner-only sharing endpoints (403)
        editor_client = _make_client("edit")
        assert (
            editor_client.post(
                f"/projects/{proj_id}/invites",
                json={"email": "new@example.com", "role": "view"},
            ).status_code
            == 403
        )
        assert (
            editor_client.patch(
                f"/projects/{proj_id}/members/{member_id}",
                json={"role": "view"},
            ).status_code
            == 403
        )
        assert editor_client.delete(f"/projects/{proj_id}/members/{member_id}").status_code == 403
        assert (
            editor_client.post(
                f"/projects/{proj_id}/transfer-ownership",
                json={"new_owner_user_uuid": member_id},
            ).status_code
            == 403
        )
        assert editor_client.delete(f"/projects/{proj_id}/invites/{invite_id}").status_code == 403

        # 2. Viewer is DENIED all mutating & LLM-executing endpoints (403)
        viewer_client = _make_client("view")
        assert (
            viewer_client.post(
                f"/projects/{proj_id}/conversations",
                json={"title": "Blocked", "visibility": "shared"},
            ).status_code
            == 403
        )
        assert (
            viewer_client.post(
                f"/projects/{proj_id}/conversations/{convo_id}/messages",
                json={"query": "Should be blocked"},
            ).status_code
            == 403
        )
        assert (
            viewer_client.post(
                f"/projects/{proj_id}/research/runs",
                json={"question": "Should be blocked", "model_set": "nvidia"},
            ).status_code
            == 403
        )
        assert (
            viewer_client.post(
                f"/projects/{proj_id}/graph/proposals",
                json={"convo_uuid": convo_id, "transcript_text": "hello"},
            ).status_code
            == 403
        )
        assert (
            viewer_client.post(
                f"/projects/{proj_id}/exports/vault",
                json={"include_ai_synthesis": True},
            ).status_code
            == 403
        )
    finally:
        app.dependency_overrides.clear()
