import asyncio
import logging

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import auth
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.cache import user_auth_cache, user_tag
from src.kc.core.config import settings
from src.kc.core.db import get_session

logger = logging.getLogger(__name__)
bearer = HTTPBearer()
optional_bearer = HTTPBearer(auto_error=False)


def _parse_dev_token(token: str) -> dict[str, str] | None:
    if not token.startswith("dev:"):
        return None
    if not settings.allow_dev_auth_tokens:
        logger.warning(
            "Rejected dev: auth token because ALLOW_DEV_AUTH_TOKENS is disabled "
            "(set ALLOW_DEV_AUTH_TOKENS=true for local dev without Firebase Auth Emulator, "
            "or sign in via Firebase Auth)."
        )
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
        except Exception as exc:
            if not creds.credentials.startswith("dev:"):
                logger.warning("Firebase ID token verification failed (%s)", type(exc).__name__)
            raise HTTPException(401, "Invalid or expired token") from exc

    uid = decoded["uid"]
    use_cache = isinstance(session, AsyncSession)
    cache_key = f"uid:{uid}"
    if use_cache:
        hit, cached_user = user_auth_cache.get(cache_key)
        if hit and cached_user is not None:
            return cached_user

    params = {
        "uid": uid,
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
                    RETURNING user_uuid, email, display_name, plan, created_at, deleted_at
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
        # In explicit local dev-token mode (ALLOW_DEV_AUTH_TOKENS=true), also allow dev: tokens to relink
        # to an existing local email row (e.g. previously created under Firebase Auth Emulator).
        can_relink = bool(decoded.get("email_verified")) or (
            is_dev_token and bool(settings.allow_dev_auth_tokens)
        )
        relink_sql = """
            UPDATE users
            SET firebase_uid = :uid,
                display_name = COALESCE(:name, display_name),
                last_seen_at = now()
            WHERE email = :email
              AND (:can_relink OR firebase_uid LIKE 'dev\\_%' ESCAPE '\\')
            RETURNING user_uuid, email, display_name, plan, created_at, deleted_at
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
    if use_cache:
        row_dict = dict(row)
        user_auth_cache.set(
            cache_key,
            row_dict,
            ttl=60.0,
            tags=(user_tag(str(row_dict["user_uuid"])),),
        )
        return row_dict
    return row


async def get_optional_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(optional_bearer),
    session=Depends(get_session),
):
    """Return the authenticated user dict if a valid Bearer token is present, else None."""
    if creds is None or not (creds.credentials or "").strip():
        return None
    try:
        return await get_current_user(creds=creds, session=session)
    except HTTPException:
        return None
