import asyncio

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import auth
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from src.kc.core.config import settings
from src.kc.core.db import get_session

bearer = HTTPBearer()


def _parse_dev_token(token: str) -> dict[str, str] | None:
    if not token.startswith("dev:"):
        return None
    if settings.queue_dispatcher != "local" and not settings.firebase_auth_emulator_host:
        return None
    parts = token.split(":", 3)
    if len(parts) == 4:
        _, uid, email, name = parts
    elif len(parts) == 3:
        _, email, name = parts
        uid = f"dev_{email}"
    elif len(parts) == 2 and parts[1]:
        email = parts[1]
        uid = f"dev_{email}"
        name = email.split("@")[0]
    else:
        return None
    if not uid or not email:
        return None
    return {"uid": uid, "email": email, "name": name or email}


async def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(bearer),
    session=Depends(get_session),
):
    decoded = _parse_dev_token(creds.credentials)
    is_dev_token = decoded is not None
    if decoded is None:
        try:
            decoded = await asyncio.to_thread(auth.verify_id_token, creds.credentials)
        except Exception:
            raise HTTPException(401, "Invalid or expired token")

    params = {
        "uid": decoded["uid"],
        "email": decoded.get("email"),
        "name": decoded.get("name"),
    }
    try:
        row = (
            await session.execute(
                text("""
                    INSERT INTO users (firebase_uid, email, display_name)
                    VALUES (:uid, :email, :name)
                    ON CONFLICT (firebase_uid) DO UPDATE SET last_seen_at = now()
                    RETURNING user_uuid, email, display_name, deleted_at
                """),
                params,
            )
        ).mappings().one()
    except IntegrityError as exc:
        await session.rollback()
        email = params["email"]
        if not email or "users_email_key" not in str(exc):
            raise
        # Relink verified Firebase users (e.g. after switching Firebase projects or migrating a dev_ user)
        # while preserving their existing user_uuid, projects, and memberships.
        can_relink = bool(decoded.get("email_verified")) or is_dev_token
        relink_sql = """
            UPDATE users
            SET firebase_uid = :uid,
                display_name = COALESCE(:name, display_name),
                last_seen_at = now()
            WHERE email = :email
              AND (:can_relink OR firebase_uid LIKE 'dev\\_%' ESCAPE '\\')
            RETURNING user_uuid, email, display_name, deleted_at
        """
        row = (
            await session.execute(
                text(relink_sql),
                {**params, "can_relink": can_relink},
            )
        ).mappings().one_or_none()
        if row is None:
            raise HTTPException(
                409,
                "An account with this email already exists. Please verify your email or sign in with your original provider.",
            ) from exc

    await session.commit()
    if row["deleted_at"]:
        raise HTTPException(403, "Account deleted")
    return row
