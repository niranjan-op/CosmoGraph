"""Strict 3-tier project Role-Based Access Control (RBAC): view < edit < owner."""
from __future__ import annotations

from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.modules.chat.conversations import verify_project_membership

ProjectRole = Literal["owner", "edit", "view"]

ROLE_RANK: dict[str, int] = {
    "view": 0,
    "edit": 1,
    "owner": 2,
}


def role_satisfies(actual: str, min_role: ProjectRole) -> bool:
    """Return True if `actual` meets or exceeds `min_role` in the RBAC hierarchy."""
    return ROLE_RANK.get(str(actual).strip().lower(), -1) >= ROLE_RANK[min_role]


async def require_role(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    min_role: ProjectRole = "view",
) -> ProjectRole:
    """Verify membership in `project_uuid` and enforce `min_role`, raising `PermissionError` on denial."""
    actual_role = await verify_project_membership(
        session,
        project_uuid=str(project_uuid),
        user_uuid=str(user_uuid),
        require_write=False,
    )
    if not role_satisfies(actual_role, min_role):
        if min_role == "owner":
            raise PermissionError("Only the project owner can perform this action")
        if min_role == "edit":
            raise PermissionError("Viewer role is read-only; editor or owner access is required")
        raise PermissionError("Insufficient permissions in this project")
    return actual_role  # type: ignore[return-value]
