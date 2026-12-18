"""Project sharing, invite lifecycle, and member role management service."""
from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.cache import (
    invalidate_project_cache,
    invalidate_user_cache,
    read_response_cache,
)
from src.kc.core.config import settings
from src.kc.modules.sharing.notifier import (
    InviteEmailPayload,
    InviteNotifier,
    get_invite_notifier,
)
from src.kc.modules.sharing.rbac import ProjectRole

InviteRole = Literal["edit", "view"]


class SharingError(Exception):
    status_code: int = 400

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class SharingBadRequestError(SharingError):
    status_code = 400


class SharingForbiddenError(SharingError):
    status_code = 403


class SharingNotFoundError(SharingError):
    status_code = 404


class SharingConflictError(SharingError):
    status_code = 409


class SharingGoneError(SharingError):
    status_code = 410


def _iso(val: Any) -> str | None:
    if val is None:
        return None
    if hasattr(val, "isoformat"):
        return str(val.isoformat())
    return str(val)


def _normalize_email(raw: str) -> str:
    clean = (raw or "").strip().lower()
    if "@" not in clean:
        raise SharingBadRequestError("Enter a valid collaborator email address")
    local, domain = clean.rsplit("@", 1)
    if not local or not domain or "." not in domain or " " in clean:
        raise SharingBadRequestError("Enter a valid collaborator email address")
    return clean


def _mask_email(email: str) -> str:
    clean = (email or "").strip()
    if "@" not in clean:
        return "***"
    local, domain = clean.split("@", 1)
    if len(local) <= 2:
        masked_local = local[:1] + "***"
    else:
        masked_local = local[:2] + "***"
    return f"{masked_local}@{domain}"


def generate_invite_token() -> tuple[str, str]:
    """Return `(raw_token, sha256_hex_digest)` for a shareable invite link."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_invite_token(raw)


def hash_invite_token(raw_token: str) -> str:
    return hashlib.sha256((raw_token or "").strip().encode("utf-8")).hexdigest()


def build_invite_url(raw_token: str, *, origin: str | None = None) -> str:
    base = (origin or settings.app_public_url or "http://localhost:5173").strip().rstrip("/")
    return f"{base}/invites/{raw_token}"


def _is_expired(expires_at: Any, *, now: datetime | None = None) -> bool:
    if expires_at is None:
        return False
    ref = now or datetime.now(UTC)
    if isinstance(expires_at, str):
        try:
            dt = datetime.fromisoformat(expires_at)
        except ValueError:
            return False
    else:
        dt = expires_at
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt <= ref


def _invite_status(row: Any, *, now: datetime | None = None) -> Literal["pending", "accepted", "declined", "revoked", "expired"]:
    if row.get("accepted_at") is not None:
        return "accepted"
    if row.get("revoked_at") is not None:
        return "revoked"
    if row.get("declined_at") is not None:
        return "declined"
    if _is_expired(row.get("expires_at"), now=now):
        return "expired"
    return "pending"


def _serialize_invite_row(
    row: Any,
    *,
    invite_url: str | None = None,
    delivery: dict[str, Any] | None = None,
) -> dict[str, Any]:
    status = _invite_status(row)
    payload: dict[str, Any] = {
        "invite_uuid": str(row["invite_uuid"]),
        "project_uuid": str(row["project_uuid"]),
        "email": row["email"],
        "role": row["role"],
        "invited_by": str(row["invited_by"]),
        "inviter_name": row.get("inviter_name") or None,
        "inviter_email": row.get("inviter_email") or None,
        "status": status,
        "is_expired": status == "expired",
        "expires_at": _iso(row.get("expires_at")),
        "accepted_at": _iso(row.get("accepted_at")),
        "declined_at": _iso(row.get("declined_at")),
        "revoked_at": _iso(row.get("revoked_at")),
        "last_sent_at": _iso(row.get("last_sent_at")),
        "created_at": _iso(row.get("created_at")),
    }
    if invite_url is not None:
        payload["invite_url"] = invite_url
    if delivery is not None:
        payload["delivery"] = delivery
    return payload


def _invalidate_sharing_caches(project_uuid: str, *user_uuids: str | None) -> None:
    invalidate_project_cache(str(project_uuid))
    for uid in user_uuids:
        if uid:
            invalidate_user_cache(str(uid))
    read_response_cache.invalidate_tag("global:projects")
    read_response_cache.invalidate_tag("global:boards")


async def list_project_access(
    session: AsyncSession,
    *,
    project_uuid: str,
    caller_user_uuid: str,
    caller_role: ProjectRole,
) -> dict[str, Any]:
    """Return active project members, seat counts, and (for owners) pending invitations."""
    proj = (
        await session.execute(
            text(
                """
                SELECT project_uuid, name, max_members
                FROM projects
                WHERE project_uuid = :p AND deleted_at IS NULL
                """
            ),
            {"p": str(project_uuid)},
        )
    ).mappings().one_or_none()
    if proj is None:
        raise SharingNotFoundError("Project not found")

    member_rows = (
        await session.execute(
            text(
                """
                SELECT pm.user_uuid, pm.role, pm.joined_at, u.email, u.display_name
                FROM project_members pm
                JOIN users u ON u.user_uuid = pm.user_uuid
                WHERE pm.project_uuid = :p AND u.deleted_at IS NULL
                ORDER BY
                    CASE pm.role WHEN 'owner' THEN 0 WHEN 'edit' THEN 1 ELSE 2 END,
                    pm.joined_at ASC
                """
            ),
            {"p": str(project_uuid)},
        )
    ).mappings().all()

    members = [
        {
            "user_uuid": str(r["user_uuid"]),
            "email": r["email"],
            "display_name": r.get("display_name") or None,
            "role": r["role"],
            "joined_at": _iso(r.get("joined_at")),
            "is_self": str(r["user_uuid"]) == str(caller_user_uuid),
        }
        for r in member_rows
    ]

    invite_rows = (
        await session.execute(
            text(
                """
                SELECT inv.invite_uuid, inv.project_uuid, inv.email, inv.role, inv.invited_by,
                       inv.expires_at, inv.accepted_at, inv.declined_at, inv.revoked_at,
                       inv.last_sent_at, inv.created_at,
                       u.email AS inviter_email, u.display_name AS inviter_name
                FROM invites inv
                LEFT JOIN users u ON u.user_uuid = inv.invited_by
                WHERE inv.project_uuid = :p
                  AND inv.accepted_at IS NULL
                  AND inv.declined_at IS NULL
                  AND inv.revoked_at IS NULL
                ORDER BY inv.created_at ASC
                """
            ),
            {"p": str(project_uuid)},
        )
    ).mappings().all()

    now = datetime.now(UTC)
    active_pending_count = sum(1 for r in invite_rows if _invite_status(r, now=now) == "pending")
    invites = (
        [_serialize_invite_row(r) for r in invite_rows]
        if caller_role == "owner"
        else []
    )
    max_members = int(proj["max_members"] if proj.get("max_members") is not None else 4)
    return {
        "project_uuid": str(proj["project_uuid"]),
        "project_name": proj["name"],
        "caller_role": caller_role,
        "max_members": max_members,
        "active_members_count": len(members),
        "pending_invites_count": active_pending_count,
        "seats_used": len(members) + active_pending_count,
        "members": members,
        "invites": invites,
    }


async def create_invite(
    session: AsyncSession,
    *,
    project_uuid: str,
    inviter_user: dict[str, Any],
    email: str,
    role: InviteRole = "edit",
    app_origin: str | None = None,
    notifier: InviteNotifier | None = None,
) -> dict[str, Any]:
    """Create a tokenized email-bound invite, enforce seat limits, and trigger delivery pipeline."""
    clean_email = _normalize_email(email)
    inviter_email = str(inviter_user.get("email") or "").strip().lower()
    if inviter_email and clean_email == inviter_email:
        raise SharingBadRequestError("You are already a member of this project")

    proj = (
        await session.execute(
            text(
                """
                SELECT project_uuid, name, max_members
                FROM projects
                WHERE project_uuid = :p AND deleted_at IS NULL
                FOR UPDATE
                """
            ),
            {"p": str(project_uuid)},
        )
    ).mappings().one_or_none()
    if proj is None:
        raise SharingNotFoundError("Project not found")

    existing_member = (
        await session.execute(
            text(
                """
                SELECT pm.user_uuid
                FROM project_members pm
                JOIN users u ON u.user_uuid = pm.user_uuid
                WHERE pm.project_uuid = :p
                  AND lower(u.email) = :email
                  AND u.deleted_at IS NULL
                """
            ),
            {"p": str(project_uuid), "email": clean_email},
        )
    ).scalar_one_or_none()
    if existing_member is not None:
        raise SharingConflictError("User is already a member of this project")

    # Auto-close any expired unaccepted invites for this project+email so re-inviting succeeds cleanly.
    await session.execute(
        text(
            """
            UPDATE invites
            SET revoked_at = now()
            WHERE project_uuid = :p
              AND lower(email) = :email
              AND accepted_at IS NULL
              AND declined_at IS NULL
              AND revoked_at IS NULL
              AND expires_at <= now()
            """
        ),
        {"p": str(project_uuid), "email": clean_email},
    )

    member_count = int(
        (
            await session.execute(
                text(
                    """
                    SELECT count(*)
                    FROM project_members pm
                    JOIN users u ON u.user_uuid = pm.user_uuid
                    WHERE pm.project_uuid = :p AND u.deleted_at IS NULL
                    """
                ),
                {"p": str(project_uuid)},
            )
        ).scalar_one()
    )
    active_invites = (
        await session.execute(
            text(
                """
                SELECT invite_uuid, email
                FROM invites
                WHERE project_uuid = :p
                  AND accepted_at IS NULL
                  AND declined_at IS NULL
                  AND revoked_at IS NULL
                  AND expires_at > now()
                """
            ),
            {"p": str(project_uuid)},
        )
    ).mappings().all()

    if any(str(inv["email"]).strip().lower() == clean_email for inv in active_invites):
        raise SharingConflictError("Collaborator has already been invited to this project")

    max_members = int(proj["max_members"] if proj.get("max_members") is not None else 4)
    if member_count + len(active_invites) >= max_members:
        raise SharingBadRequestError(f"Project member limit reached ({max_members} members max)")

    raw_token, token_hash = generate_invite_token()
    expires_at = datetime.now(UTC) + timedelta(days=max(1, int(settings.invite_ttl_days)))
    created = (
        await session.execute(
            text(
                """
                INSERT INTO invites (
                    project_uuid, email, role, invited_by, expires_at, token_hash, last_sent_at
                )
                VALUES (:p, :email, :role, :u, :exp, :th, now())
                RETURNING invite_uuid, project_uuid, email, role, invited_by,
                          expires_at, accepted_at, declined_at, revoked_at, last_sent_at, created_at
                """
            ),
            {
                "p": str(project_uuid),
                "email": clean_email,
                "role": role,
                "u": str(inviter_user["user_uuid"]),
                "exp": expires_at,
                "th": token_hash,
            },
        )
    ).mappings().one()
    await session.commit()
    _invalidate_sharing_caches(str(project_uuid))

    invite_url = build_invite_url(raw_token, origin=app_origin)
    active_notifier = notifier or get_invite_notifier()
    delivery = await active_notifier.send_invite(
        InviteEmailPayload(
            to_email=clean_email,
            project_name=str(proj["name"]),
            role=role,
            inviter_name=str(inviter_user.get("display_name") or inviter_email or "A teammate"),
            inviter_email=inviter_email,
            invite_url=invite_url,
            expires_at_iso=_iso(created.get("expires_at")),
        )
    )
    return _serialize_invite_row(
        {
            **dict(created),
            "inviter_name": inviter_user.get("display_name"),
            "inviter_email": inviter_email,
        },
        invite_url=invite_url,
        delivery=delivery.to_dict(),
    )


async def update_invite_role(
    session: AsyncSession,
    *,
    project_uuid: str,
    invite_uuid: str,
    role: InviteRole,
) -> dict[str, Any]:
    """Update the role (`edit` | `view`) on an active pending invite."""
    updated = (
        await session.execute(
            text(
                """
                UPDATE invites
                SET role = :role
                WHERE project_uuid = :p
                  AND invite_uuid = :iid
                  AND accepted_at IS NULL
                  AND declined_at IS NULL
                  AND revoked_at IS NULL
                  AND expires_at > now()
                RETURNING invite_uuid, project_uuid, email, role, invited_by,
                          expires_at, accepted_at, declined_at, revoked_at, last_sent_at, created_at
                """
            ),
            {"role": role, "p": str(project_uuid), "iid": str(invite_uuid)},
        )
    ).mappings().one_or_none()
    if updated is None:
        raise SharingNotFoundError("Active pending invite not found")
    await session.commit()
    _invalidate_sharing_caches(str(project_uuid))
    return _serialize_invite_row(updated)


async def resend_invite(
    session: AsyncSession,
    *,
    project_uuid: str,
    invite_uuid: str,
    inviter_user: dict[str, Any],
    app_origin: str | None = None,
    notifier: InviteNotifier | None = None,
) -> dict[str, Any]:
    """Rotate token, extend expiry, and re-dispatch a pending (or expired) invitation."""
    proj = (
        await session.execute(
            text("SELECT name FROM projects WHERE project_uuid = :p AND deleted_at IS NULL"),
            {"p": str(project_uuid)},
        )
    ).mappings().one_or_none()
    if proj is None:
        raise SharingNotFoundError("Project not found")

    raw_token, token_hash = generate_invite_token()
    new_exp = datetime.now(UTC) + timedelta(days=max(1, int(settings.invite_ttl_days)))
    updated = (
        await session.execute(
            text(
                """
                UPDATE invites
                SET token_hash = :th,
                    expires_at = :exp,
                    last_sent_at = now()
                WHERE project_uuid = :p
                  AND invite_uuid = :iid
                  AND accepted_at IS NULL
                  AND declined_at IS NULL
                  AND revoked_at IS NULL
                RETURNING invite_uuid, project_uuid, email, role, invited_by,
                          expires_at, accepted_at, declined_at, revoked_at, last_sent_at, created_at
                """
            ),
            {
                "th": token_hash,
                "exp": new_exp,
                "p": str(project_uuid),
                "iid": str(invite_uuid),
            },
        )
    ).mappings().one_or_none()
    if updated is None:
        raise SharingNotFoundError("Pending invite not found")
    await session.commit()
    _invalidate_sharing_caches(str(project_uuid))

    inviter_email = str(inviter_user.get("email") or "").strip().lower()
    invite_url = build_invite_url(raw_token, origin=app_origin)
    active_notifier = notifier or get_invite_notifier()
    delivery = await active_notifier.send_invite(
        InviteEmailPayload(
            to_email=str(updated["email"]),
            project_name=str(proj["name"]),
            role=updated["role"],
            inviter_name=str(inviter_user.get("display_name") or inviter_email or "A teammate"),
            inviter_email=inviter_email,
            invite_url=invite_url,
            expires_at_iso=_iso(updated.get("expires_at")),
        )
    )
    return _serialize_invite_row(
        {
            **dict(updated),
            "inviter_name": inviter_user.get("display_name"),
            "inviter_email": inviter_email,
        },
        invite_url=invite_url,
        delivery=delivery.to_dict(),
    )


async def revoke_invite(
    session: AsyncSession,
    *,
    project_uuid: str,
    invite_uuid: str,
) -> dict[str, Any]:
    """Revoke a pending invitation so its link and inbox entry can no longer be accepted."""
    revoked = (
        await session.execute(
            text(
                """
                UPDATE invites
                SET revoked_at = now()
                WHERE project_uuid = :p
                  AND invite_uuid = :iid
                  AND accepted_at IS NULL
                  AND revoked_at IS NULL
                RETURNING invite_uuid
                """
            ),
            {"p": str(project_uuid), "iid": str(invite_uuid)},
        )
    ).scalar_one_or_none()
    if revoked is None:
        raise SharingNotFoundError("Invite not found")
    await session.commit()
    _invalidate_sharing_caches(str(project_uuid))
    return {"deleted": True, "revoked": True, "invite_uuid": str(revoked)}


async def list_my_pending_invites(
    session: AsyncSession,
    *,
    user_email: str,
) -> list[dict[str, Any]]:
    """List active, unexpired invitations addressed to the signed-in user's email."""
    clean_email = (user_email or "").strip().lower()
    if not clean_email:
        return []
    rows = (
        await session.execute(
            text(
                """
                SELECT inv.invite_uuid, inv.project_uuid, inv.email, inv.role, inv.invited_by,
                       inv.expires_at, inv.accepted_at, inv.declined_at, inv.revoked_at,
                       inv.last_sent_at, inv.created_at,
                       p.name AS project_name, p.description AS project_description,
                       u.email AS inviter_email, u.display_name AS inviter_name
                FROM invites inv
                JOIN projects p ON p.project_uuid = inv.project_uuid
                LEFT JOIN users u ON u.user_uuid = inv.invited_by
                WHERE lower(inv.email) = :email
                  AND inv.accepted_at IS NULL
                  AND inv.declined_at IS NULL
                  AND inv.revoked_at IS NULL
                  AND inv.expires_at > now()
                  AND p.deleted_at IS NULL
                ORDER BY inv.created_at DESC
                """
            ),
            {"email": clean_email},
        )
    ).mappings().all()
    return [
        {
            **_serialize_invite_row(r),
            "project_name": r["project_name"],
            "project_description": r.get("project_description"),
        }
        for r in rows
    ]


async def get_invite_preview_by_token(
    session: AsyncSession,
    *,
    raw_token: str,
    current_user: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fetch a safe preview for an invite link token (masks email for unauthenticated callers)."""
    token_hash = hash_invite_token(raw_token)
    row = (
        await session.execute(
            text(
                """
                SELECT inv.invite_uuid, inv.project_uuid, inv.email, inv.role, inv.invited_by,
                       inv.expires_at, inv.accepted_at, inv.declined_at, inv.revoked_at,
                       inv.last_sent_at, inv.created_at,
                       p.name AS project_name, p.description AS project_description,
                       p.deleted_at AS project_deleted_at,
                       u.display_name AS inviter_name, u.email AS inviter_email
                FROM invites inv
                JOIN projects p ON p.project_uuid = inv.project_uuid
                LEFT JOIN users u ON u.user_uuid = inv.invited_by
                WHERE inv.token_hash = :th
                """
            ),
            {"th": token_hash},
        )
    ).mappings().one_or_none()
    if row is None or row.get("project_deleted_at") is not None:
        raise SharingNotFoundError("Invitation link is invalid or no longer exists")

    status = _invite_status(row)
    preview: dict[str, Any] = {
        "invite_uuid": str(row["invite_uuid"]),
        "project_uuid": str(row["project_uuid"]),
        "project_name": row["project_name"],
        "project_description": row.get("project_description"),
        "role": row["role"],
        "inviter_name": row.get("inviter_name") or _mask_email(str(row.get("inviter_email") or "")),
        "invited_email_masked": _mask_email(str(row["email"])),
        "status": status,
        "expires_at": _iso(row.get("expires_at")),
        "created_at": _iso(row.get("created_at")),
    }
    if current_user is not None:
        caller_email = str(current_user.get("email") or "").strip().lower()
        email_matches = bool(caller_email) and caller_email == str(row["email"]).strip().lower()
        preview["email_matches"] = email_matches
        preview["signed_in_email"] = caller_email
        if email_matches:
            preview["invited_email"] = row["email"]
        existing_role = (
            await session.execute(
                text(
                    """
                    SELECT role FROM project_members
                    WHERE project_uuid = :p AND user_uuid = :u
                    """
                ),
                {"p": str(row["project_uuid"]), "u": str(current_user["user_uuid"])},
            )
        ).scalar_one_or_none()
        preview["already_member"] = existing_role is not None
        preview["existing_role"] = existing_role
    return preview


async def _load_invite_for_action(
    session: AsyncSession,
    *,
    invite_uuid: str | None = None,
    raw_token: str | None = None,
) -> dict[str, Any]:
    if raw_token:
        where_clause = "inv.token_hash = :lookup"
        lookup_val = hash_invite_token(raw_token)
    elif invite_uuid:
        where_clause = "inv.invite_uuid = :lookup"
        lookup_val = str(invite_uuid)
    else:
        raise SharingBadRequestError("Invite identifier is required")

    row = (
        await session.execute(
            text(
                f"""
                SELECT inv.invite_uuid, inv.project_uuid, inv.email, inv.role, inv.invited_by,
                       inv.expires_at, inv.accepted_at, inv.declined_at, inv.revoked_at,
                       p.name AS project_name, p.max_members, p.deleted_at AS project_deleted_at
                FROM invites inv
                JOIN projects p ON p.project_uuid = inv.project_uuid
                WHERE {where_clause}
                """
            ),
            {"lookup": lookup_val},
        )
    ).mappings().one_or_none()
    if row is None or row.get("project_deleted_at") is not None:
        raise SharingNotFoundError("Invitation not found")
    return dict(row)


async def accept_invite(
    session: AsyncSession,
    *,
    user: dict[str, Any],
    invite_uuid: str | None = None,
    raw_token: str | None = None,
) -> dict[str, Any]:
    """Accept an email-bound invitation by UUID (inbox) or raw token (link)."""
    inv = await _load_invite_for_action(session, invite_uuid=invite_uuid, raw_token=raw_token)
    caller_email = str(user.get("email") or "").strip().lower()
    invited_email = str(inv["email"]).strip().lower()
    if not caller_email or caller_email != invited_email:
        raise SharingForbiddenError(
            "This invitation was sent to a different email address. Sign in with the invited email to accept."
        )

    status = _invite_status(inv)
    project_uuid = str(inv["project_uuid"])
    user_uuid = str(user["user_uuid"])

    # Lock project row to enforce seat limits safely under concurrent accepts.
    proj = (
        await session.execute(
            text(
                """
                SELECT project_uuid, name, max_members
                FROM projects
                WHERE project_uuid = :p AND deleted_at IS NULL
                FOR UPDATE
                """
            ),
            {"p": project_uuid},
        )
    ).mappings().one_or_none()
    if proj is None:
        raise SharingNotFoundError("Project not found")

    existing_role = (
        await session.execute(
            text(
                """
                SELECT role FROM project_members
                WHERE project_uuid = :p AND user_uuid = :u
                """
            ),
            {"p": project_uuid, "u": user_uuid},
        )
    ).scalar_one_or_none()
    if existing_role is not None:
        if inv.get("accepted_at") is None and status == "pending":
            await session.execute(
                text("UPDATE invites SET accepted_at = now() WHERE invite_uuid = :iid"),
                {"iid": str(inv["invite_uuid"])},
            )
            await session.commit()
            _invalidate_sharing_caches(project_uuid, user_uuid)
        return {
            "accepted": True,
            "already_member": True,
            "project_uuid": project_uuid,
            "project_name": str(proj["name"]),
            "role": str(existing_role),
        }

    if status == "revoked":
        raise SharingGoneError("This invitation was revoked")
    if status == "declined":
        raise SharingGoneError("This invitation was declined")
    if status == "expired":
        raise SharingGoneError("This invitation has expired")
    if status == "accepted":
        raise SharingGoneError("This invitation has already been used")

    member_count = int(
        (
            await session.execute(
                text(
                    """
                    SELECT count(*)
                    FROM project_members pm
                    JOIN users u ON u.user_uuid = pm.user_uuid
                    WHERE pm.project_uuid = :p AND u.deleted_at IS NULL
                    """
                ),
                {"p": project_uuid},
            )
        ).scalar_one()
    )
    max_members = int(proj["max_members"] if proj.get("max_members") is not None else 4)
    if member_count >= max_members:
        raise SharingBadRequestError(f"Project member limit reached ({max_members} members max)")

    await session.execute(
        text(
            """
            INSERT INTO project_members (project_uuid, user_uuid, role)
            VALUES (:p, :u, :role)
            ON CONFLICT (project_uuid, user_uuid) DO NOTHING
            """
        ),
        {"p": project_uuid, "u": user_uuid, "role": inv["role"]},
    )
    await session.execute(
        text("UPDATE invites SET accepted_at = now() WHERE invite_uuid = :iid"),
        {"iid": str(inv["invite_uuid"])},
    )
    await session.commit()
    _invalidate_sharing_caches(project_uuid, user_uuid)
    return {
        "accepted": True,
        "already_member": False,
        "project_uuid": project_uuid,
        "project_name": str(proj["name"]),
        "role": str(inv["role"]),
    }


async def decline_invite(
    session: AsyncSession,
    *,
    user: dict[str, Any],
    invite_uuid: str | None = None,
    raw_token: str | None = None,
) -> dict[str, Any]:
    """Decline a pending invitation addressed to the signed-in user."""
    inv = await _load_invite_for_action(session, invite_uuid=invite_uuid, raw_token=raw_token)
    caller_email = str(user.get("email") or "").strip().lower()
    if not caller_email or caller_email != str(inv["email"]).strip().lower():
        raise SharingForbiddenError("This invitation was sent to a different email address.")

    status = _invite_status(inv)
    if status != "pending":
        raise SharingGoneError(f"Invitation cannot be declined (status: {status})")

    await session.execute(
        text("UPDATE invites SET declined_at = now() WHERE invite_uuid = :iid"),
        {"iid": str(inv["invite_uuid"])},
    )
    await session.commit()
    _invalidate_sharing_caches(str(inv["project_uuid"]), str(user["user_uuid"]))
    return {"declined": True, "invite_uuid": str(inv["invite_uuid"])}


async def update_member_role(
    session: AsyncSession,
    *,
    project_uuid: str,
    target_user_uuid: str,
    new_role: InviteRole,
) -> dict[str, Any]:
    """Owner-only: change a non-owner member's role between `edit` and `view`."""
    current = (
        await session.execute(
            text(
                """
                SELECT pm.user_uuid, pm.role, u.email, u.display_name
                FROM project_members pm
                JOIN users u ON u.user_uuid = pm.user_uuid
                WHERE pm.project_uuid = :p AND pm.user_uuid = :u
                """
            ),
            {"p": str(project_uuid), "u": str(target_user_uuid)},
        )
    ).mappings().one_or_none()
    if current is None:
        raise SharingNotFoundError("Member not found in this project")
    if current["role"] == "owner":
        raise SharingBadRequestError("Transfer ownership to change the project owner's role")

    await session.execute(
        text(
            """
            UPDATE project_members
            SET role = :role
            WHERE project_uuid = :p AND user_uuid = :u
            """
        ),
        {"role": new_role, "p": str(project_uuid), "u": str(target_user_uuid)},
    )
    await session.commit()
    _invalidate_sharing_caches(str(project_uuid), str(target_user_uuid))
    return {
        "user_uuid": str(current["user_uuid"]),
        "email": current["email"],
        "display_name": current.get("display_name") or None,
        "role": new_role,
    }


async def remove_member(
    session: AsyncSession,
    *,
    project_uuid: str,
    target_user_uuid: str,
) -> dict[str, Any]:
    """Owner-only: remove a non-owner member from the project."""
    current_role = (
        await session.execute(
            text(
                """
                SELECT role FROM project_members
                WHERE project_uuid = :p AND user_uuid = :u
                """
            ),
            {"p": str(project_uuid), "u": str(target_user_uuid)},
        )
    ).scalar_one_or_none()
    if current_role is None:
        raise SharingNotFoundError("Member not found in this project")
    if str(current_role) == "owner":
        raise SharingBadRequestError(
            "Project owner cannot be removed. Transfer ownership or delete the project instead."
        )

    await session.execute(
        text(
            """
            DELETE FROM project_members
            WHERE project_uuid = :p AND user_uuid = :u
            """
        ),
        {"p": str(project_uuid), "u": str(target_user_uuid)},
    )
    await session.commit()
    _invalidate_sharing_caches(str(project_uuid), str(target_user_uuid))
    return {"removed": True, "user_uuid": str(target_user_uuid)}


async def leave_project(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
) -> dict[str, Any]:
    """Allow a non-owner member to leave a shared project."""
    current_role = (
        await session.execute(
            text(
                """
                SELECT role FROM project_members
                WHERE project_uuid = :p AND user_uuid = :u
                """
            ),
            {"p": str(project_uuid), "u": str(user_uuid)},
        )
    ).scalar_one_or_none()
    if current_role is None:
        raise SharingNotFoundError("Not a member of this project")
    if str(current_role) == "owner":
        raise SharingBadRequestError(
            "Project owner cannot leave without transferring ownership or deleting the project."
        )

    await session.execute(
        text(
            """
            DELETE FROM project_members
            WHERE project_uuid = :p AND user_uuid = :u
            """
        ),
        {"p": str(project_uuid), "u": str(user_uuid)},
    )
    await session.commit()
    _invalidate_sharing_caches(str(project_uuid), str(user_uuid))
    return {"left": True, "project_uuid": str(project_uuid)}


async def transfer_ownership(
    session: AsyncSession,
    *,
    project_uuid: str,
    current_owner_uuid: str,
    new_owner_uuid: str,
) -> dict[str, Any]:
    """Atomically transfer project ownership to an existing member (demoting current owner to `edit`)."""
    if str(current_owner_uuid) == str(new_owner_uuid):
        raise SharingBadRequestError("You are already the project owner")

    # Lock all membership rows for this project to preserve the `project_one_owner` invariant.
    rows = (
        await session.execute(
            text(
                """
                SELECT user_uuid, role
                FROM project_members
                WHERE project_uuid = :p
                FOR UPDATE
                """
            ),
            {"p": str(project_uuid)},
        )
    ).mappings().all()
    by_user = {str(r["user_uuid"]): str(r["role"]) for r in rows}
    if by_user.get(str(current_owner_uuid)) != "owner":
        raise SharingForbiddenError("Only the project owner can transfer ownership")
    if str(new_owner_uuid) not in by_user:
        raise SharingNotFoundError("Target user is not a member of this project")

    # Demote first so the partial unique index `project_one_owner` is never violated mid-transaction.
    await session.execute(
        text(
            """
            UPDATE project_members
            SET role = 'edit'
            WHERE project_uuid = :p AND user_uuid = :old_owner
            """
        ),
        {"p": str(project_uuid), "old_owner": str(current_owner_uuid)},
    )
    await session.execute(
        text(
            """
            UPDATE project_members
            SET role = 'owner'
            WHERE project_uuid = :p AND user_uuid = :new_owner
            """
        ),
        {"p": str(project_uuid), "new_owner": str(new_owner_uuid)},
    )
    await session.commit()
    _invalidate_sharing_caches(str(project_uuid), str(current_owner_uuid), str(new_owner_uuid))
    return {
        "transferred": True,
        "project_uuid": str(project_uuid),
        "previous_owner_uuid": str(current_owner_uuid),
        "new_owner_uuid": str(new_owner_uuid),
    }
