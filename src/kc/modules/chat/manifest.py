"""Workspace manifest builder injected into the simple agent's system prompt each turn (D029 §6.1)."""
from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

MAX_FILE_DESCRIPTION_CHARS = 200
MAX_PROJECT_DESCRIPTION_CHARS = 600


def _truncate(value: str, limit: int) -> str:
    cleaned = " ".join((value or "").strip().split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(1, limit - 1)].rstrip() + "…"


def _format_expertise(raw: Any) -> list[str]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    if not isinstance(raw, list):
        return []
    items: list[str] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        area = str(entry.get("area") or "").strip()
        level = str(entry.get("level") or "").strip()
        if area and level:
            items.append(f"{area} ({level})")
        elif area:
            items.append(area)
    return items


async def build_workspace_manifest(
    session: AsyncSession | None,
    *,
    project_uuid: str,
    user_uuid: str,
    docs_meta: dict[str, dict[str, Any]],
    source_scope: list[str],
) -> str:
    """Build the per-turn workspace manifest (project, optional profile, ticked files only)."""
    project_name = ""
    project_description = ""
    profile_row: dict[str, Any] | None = None

    if session is not None and hasattr(session, "execute"):
        from contextlib import nullcontext

        try:
            sp_proj = session.begin_nested() if hasattr(session, "begin_nested") else nullcontext()
            async with sp_proj:
                proj_res = (
                    await session.execute(
                        text(
                            """
                            SELECT name, description
                            FROM projects
                            WHERE project_uuid = :p AND deleted_at IS NULL
                            """
                        ),
                        {"p": str(project_uuid)},
                    )
                ).mappings().first()
                if proj_res:
                    project_name = str(proj_res.get("name") or "").strip()
                    project_description = str(proj_res.get("description") or "").strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Workspace manifest project lookup skipped: %s", exc)

        if user_uuid:
            try:
                sp_prof = session.begin_nested() if hasattr(session, "begin_nested") else nullcontext()
                async with sp_prof:
                    prof_res = (
                        await session.execute(
                            text(
                                """
                                SELECT name, profession, interests, expertise
                                FROM user_profiles
                                WHERE user_uuid = :u
                                """
                            ),
                            {"u": str(user_uuid)},
                        )
                    ).mappings().first()
                    if prof_res:
                        profile_row = dict(prof_res)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Workspace manifest user_profiles lookup skipped: %s", exc)

    lines: list[str] = []
    lines.append(f"Project: {project_name or str(project_uuid)}")

    if project_description:
        lines.append(f"Project description: {_truncate(project_description, MAX_PROJECT_DESCRIPTION_CHARS)}")

    if profile_row:
        p_parts: list[str] = []
        p_name = str(profile_row.get("name") or "").strip()
        p_prof = str(profile_row.get("profession") or "").strip()
        raw_interests = profile_row.get("interests") or []
        p_interests = (
            [str(i).strip()[:80] for i in raw_interests if str(i).strip()][:20] if isinstance(raw_interests, list) else []
        )
        p_expertise = _format_expertise(profile_row.get("expertise"))
        if p_name:
            p_parts.append(f"Name: {p_name}")
        if p_prof:
            p_parts.append(f"Profession: {p_prof}")
        if p_interests:
            p_parts.append(f"Interests: {', '.join(p_interests)}")
        if p_expertise:
            p_parts.append(f"Expertise: {', '.join(p_expertise)}")
        if p_parts:
            lines.append("User profile (self-reported, for tailoring explanations, not evidence):")
            for part in p_parts:
                lines.append(f"  {part}")

    ticked_ids = [str(d) for d in source_scope if str(d) in docs_meta]
    lines.append(f"Accessible files: {len(ticked_ids)}")
    for doc_id in ticked_ids:
        meta = docs_meta[doc_id]
        filename = str(meta.get("filename") or doc_id).strip()
        doc_kind = str(meta.get("doc_kind") or "other").strip()
        raw_pages = meta.get("page_count")
        meta_bits = [doc_kind]
        if isinstance(raw_pages, (int, float)) and int(raw_pages) > 0:
            p_cnt = int(raw_pages)
            meta_bits.append(f"{p_cnt} {'page' if p_cnt == 1 else 'pages'}")
        meta_str = ", ".join(meta_bits)
        raw_desc = str(meta.get("description") or "").strip()
        if raw_desc:
            desc = _truncate(raw_desc, MAX_FILE_DESCRIPTION_CHARS)
            lines.append(f"- {filename} ({meta_str}): {desc}")
        else:
            lines.append(f"- {filename} ({meta_str})")

    return "\n".join(lines)
