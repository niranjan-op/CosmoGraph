"""Chat window limits and rolling conversation compaction (summary memory + recent verbatim turns)."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.db import SessionLocal
from src.kc.core.llm import scrub_secrets
from src.kc.core.models import (
    ainvoke_metered,
    chat_model_for_request,
    extract_message_usage_tokens,
    message_text,
)
from src.kc.modules.chat.turns import post_turn_tasks
from src.kc.modules.usage.budget import (
    AppShutdownError,
    assert_not_shutdown_sync,
    consume_global_resource,
    reconcile_llm_token_cost,
    usd_to_micros,
)

logger = logging.getLogger(__name__)


def _iso_ts(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.isoformat()
    return str(val)

COMPACTION_SYSTEM_PROMPT = """\
You are compacting older turns of an engineering project conversation into a concise, accurate rolling
memory summary so the assistant remembers every goal, constraint, and decision without keeping hundreds
of old messages in the prompt.

Merge the existing summary (if provided) with the newly aged-out turns into clean Markdown under the
character budget using ONLY these sections:
## Goals & Context
## User Constraints & Assumptions
## Key Decisions & Findings Discussed
## Open Threads

Rules:
- Preserve exact decision codes (e.g. D001, D017), file names, metrics, budgets, and component names verbatim.
- Record user-stated preferences, constraints, and proposed changes accurately.
- Never invent facts not present in the existing summary or the messages being compacted.
- Keep it crisp, scannable, and under {max_chars} characters.
"""


class ConversationWindowFullError(Exception):
    """Raised when a conversation hits its hard per-thread message cap."""

    def __init__(
        self,
        *,
        convo_uuid: str,
        message_count: int,
        max_messages: int,
        has_summary: bool,
    ) -> None:
        self.convo_uuid = str(convo_uuid)
        self.message_count = int(message_count)
        self.max_messages = int(max_messages)
        self.has_summary = bool(has_summary)
        super().__init__(
            f"This conversation reached the {self.max_messages}-message window limit "
            f"({self.message_count}/{self.max_messages} messages). Start a new chat with your "
            "compacted summary to continue seamlessly."
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": "CONVERSATION_WINDOW_FULL",
            "message": str(self),
            "convo_uuid": self.convo_uuid,
            "message_count": self.message_count,
            "max_messages": self.max_messages,
            "has_summary": self.has_summary,
        }


async def get_conversation_window_state(
    session: AsyncSession,
    convo_uuid: str,
) -> dict[str, Any]:
    """Return compaction state + message window counts for `convo_uuid`."""
    c_str = str(convo_uuid)
    convo_row = (
        await session.execute(
            text(
                """
                SELECT summary, compacted_through_created_at, compacted_message_count, compacted_at
                FROM conversations
                WHERE convo_uuid = :c
                """
            ),
            {"c": c_str},
        )
    ).mappings().first()

    summary = str(convo_row["summary"]) if convo_row and convo_row.get("summary") else None
    wm = convo_row.get("compacted_through_created_at") if convo_row else None
    compacted_count = int(convo_row.get("compacted_message_count") or 0) if convo_row else 0
    compacted_at = convo_row.get("compacted_at") if convo_row else None

    counts_row = (
        await session.execute(
            text(
                """
                SELECT
                    count(*) AS total_messages,
                    count(*) FILTER (
                        WHERE status = 'answered'
                          AND content IS NOT NULL
                          AND (CAST(:wm AS timestamptz) IS NULL OR created_at > CAST(:wm AS timestamptz))
                    ) AS uncompacted_messages,
                    coalesce(
                        sum(length(content)) FILTER (
                            WHERE status = 'answered'
                              AND content IS NOT NULL
                              AND (CAST(:wm AS timestamptz) IS NULL OR created_at > CAST(:wm AS timestamptz))
                        ),
                        0
                    ) AS uncompacted_chars
                FROM messages
                WHERE convo_uuid = :c
                """
            ),
            {"c": c_str, "wm": wm},
        )
    ).mappings().first()

    total_messages = int(counts_row.get("total_messages") or 0) if counts_row else 0
    uncompacted_messages = int(counts_row.get("uncompacted_messages") or 0) if counts_row else 0
    uncompacted_chars = int(counts_row.get("uncompacted_chars") or 0) if counts_row else 0

    return {
        "convo_uuid": c_str,
        "summary": summary,
        "compacted_through_created_at": wm,
        "compacted_message_count": compacted_count,
        "compacted_at": _iso_ts(compacted_at),
        "total_messages": total_messages,
        "uncompacted_messages": uncompacted_messages,
        "uncompacted_chars": uncompacted_chars,
        "max_messages": settings.chat_max_messages_per_conversation,
    }


async def assert_conversation_within_window_limit(
    session: AsyncSession,
    convo_uuid: str,
    *,
    max_messages: int | None = None,
) -> dict[str, Any]:
    """Raise `ConversationWindowFullError` if `convo_uuid` has reached its hard message cap."""
    state = await get_conversation_window_state(session, convo_uuid)
    cap = int(max_messages if max_messages is not None else settings.chat_max_messages_per_conversation)
    if state["total_messages"] >= cap:
        raise ConversationWindowFullError(
            convo_uuid=str(convo_uuid),
            message_count=state["total_messages"],
            max_messages=cap,
            has_summary=bool(state.get("summary")),
        )
    return state


async def _summarize_with_llm(
    *,
    chat_model: BaseChatModel,
    existing_summary: str | None,
    to_compact: list[dict[str, Any]],
    max_chars: int,
) -> tuple[str, int, int]:
    turns_text = "\n".join(
        f"- {'User' if str(m.get('type') or '').lower() in ('human', 'user') else 'Assistant'}: "
        f"{' '.join(str(m.get('content') or '').split())[:1200]}"
        for m in to_compact
    )
    existing_block = (
        f"Existing Rolling Summary:\n{existing_summary.strip()}\n\n"
        if existing_summary and existing_summary.strip()
        else ""
    )
    prompt = f"{existing_block}Older Conversation Turns to Compact:\n{turns_text}\n\nUpdated Summary:"
    sys_prompt = COMPACTION_SYSTEM_PROMPT.format(max_chars=max_chars)

    msg = await ainvoke_metered(
        chat_model,
        [
            SystemMessage(content=sys_prompt),
            HumanMessage(content=prompt),
        ],
        session=None,
    )
    raw = message_text(msg).strip()
    in_tok, out_tok = extract_message_usage_tokens(msg)
    return raw[:max_chars], in_tok, out_tok


async def compact_conversation(
    session: AsyncSession,
    *,
    project_uuid: str,
    convo_uuid: str,
    user_uuid: str,
    model: BaseChatModel | str | None = None,
    mode: Literal["managed", "byok"] = "managed",
    byok_api_key: str | None = None,
    base_url: str | None = None,
    force: bool = False,
    keep_recent: int | None = None,
) -> dict[str, Any]:
    """Compact older uncompacted turns of `convo_uuid` into `conversations.summary`, keeping recent turns verbatim."""
    _ = (project_uuid, user_uuid)  # bound context validated by caller
    c_str = str(convo_uuid)

    convo_row = (
        await session.execute(
            text(
                """
                SELECT summary, compacted_through_created_at, compacted_message_count, compacted_at
                FROM conversations
                WHERE convo_uuid = :c
                """
            ),
            {"c": c_str},
        )
    ).mappings().first()

    existing_summary = str(convo_row["summary"]) if convo_row and convo_row.get("summary") else None
    wm = convo_row.get("compacted_through_created_at") if convo_row else None
    prev_count = int(convo_row.get("compacted_message_count") or 0) if convo_row else 0
    compacted_at_iso = _iso_ts(convo_row.get("compacted_at") if convo_row else None)

    rows = (
        await session.execute(
            text(
                """
                SELECT message_uuid, type, content, created_at
                FROM messages
                WHERE convo_uuid = :c
                  AND status = 'answered'
                  AND content IS NOT NULL
                  AND (CAST(:wm AS timestamptz) IS NULL OR created_at > CAST(:wm AS timestamptz))
                ORDER BY created_at ASC, message_uuid ASC
                """
            ),
            {"c": c_str, "wm": wm},
        )
    ).mappings().all()

    uncompacted = [dict(r) for r in rows]
    uncompacted_chars = sum(len(str(r.get("content") or "")) for r in uncompacted)

    recent_keep = int(keep_recent if keep_recent is not None else settings.chat_recent_history_messages)
    if force and len(uncompacted) <= recent_keep:
        recent_keep = min(2, max(0, len(uncompacted) - 1))

    should_run = force or (
        len(uncompacted) >= settings.chat_compact_trigger_messages
        or uncompacted_chars >= settings.chat_compact_trigger_chars
    )

    if not should_run or len(uncompacted) <= recent_keep or len(uncompacted) < 2:
        return {
            "compacted": False,
            "convo_uuid": c_str,
            "summary": existing_summary,
            "newly_compacted_messages": 0,
            "compacted_message_count": prev_count,
            "remaining_recent_messages": len(uncompacted),
            "compacted_at": compacted_at_iso,
        }

    split_idx = len(uncompacted) - recent_keep if recent_keep > 0 else len(uncompacted)
    to_compact = uncompacted[:split_idx]
    recent = uncompacted[split_idx:]
    if not to_compact:
        return {
            "compacted": False,
            "convo_uuid": c_str,
            "summary": existing_summary,
            "newly_compacted_messages": 0,
            "compacted_message_count": prev_count,
            "remaining_recent_messages": len(uncompacted),
            "compacted_at": compacted_at_iso,
        }

    max_summary_chars = int(settings.chat_summary_max_chars)
    new_summary = ""
    if mode == "managed":
        assert_not_shutdown_sync()

    if isinstance(model, BaseChatModel):
        chat_model = model
    else:
        chat_model, _ = chat_model_for_request(
            mode=mode,
            model=None if mode == "managed" else model,
            byok_api_key=byok_api_key,
            base_url=base_url,
            tier="light",
            reasoning=False,
        )

    reserved_micros = 0
    try:
        if mode == "managed":
            reserved_micros = usd_to_micros(settings.llm_min_cost_per_call_usd)
            await consume_global_resource(
                session,
                kind="llm_call",
                amount=1,
                cap=settings.global_daily_llm_calls,
                cost_micros=reserved_micros,
            )
            # Release `usage` row locks before awaiting compaction LLM call.
            if hasattr(session, "commit"):
                await session.commit()
        new_summary, in_tok, out_tok = await _summarize_with_llm(
            chat_model=chat_model,
            existing_summary=existing_summary,
            to_compact=to_compact,
            max_chars=max_summary_chars,
        )
        if mode == "managed" and (in_tok or out_tok):
            await reconcile_llm_token_cost(
                session,
                input_tokens=in_tok,
                output_tokens=out_tok,
                reserved_micros=reserved_micros,
            )
    except AppShutdownError:
        raise
    except Exception as exc:
        logger.warning("LLM compaction failed (%s): %s", c_str, scrub_secrets(str(exc)))
        if force:
            raise
        return {
            "compacted": False,
            "convo_uuid": c_str,
            "summary": existing_summary,
            "newly_compacted_messages": 0,
            "compacted_message_count": prev_count,
            "remaining_recent_messages": len(uncompacted),
            "compacted_at": compacted_at_iso,
            "error": scrub_secrets(str(exc)),
        }

    if not new_summary.strip():
        if force:
            raise RuntimeError("Compaction model returned an empty summary")
        return {
            "compacted": False,
            "convo_uuid": c_str,
            "summary": existing_summary,
            "newly_compacted_messages": 0,
            "compacted_message_count": prev_count,
            "remaining_recent_messages": len(uncompacted),
            "compacted_at": compacted_at_iso,
            "error": "Empty compaction summary",
        }

    new_wm = to_compact[-1]["created_at"]
    updated_row = (
        await session.execute(
            text(
                """
                UPDATE conversations
                SET summary = :s,
                    compacted_through_created_at = :wm,
                    compacted_message_count = COALESCE(compacted_message_count, 0) + :cnt,
                    compacted_at = now(),
                    updated_at = now()
                WHERE convo_uuid = :c
                RETURNING summary, compacted_message_count, compacted_at
                """
            ),
            {"s": new_summary, "wm": new_wm, "cnt": len(to_compact), "c": c_str},
        )
    ).mappings().first()

    final_summary = str(updated_row["summary"]) if updated_row and updated_row.get("summary") else new_summary
    final_count = (
        int(updated_row["compacted_message_count"])
        if updated_row and updated_row.get("compacted_message_count") is not None
        else prev_count + len(to_compact)
    )
    final_ts = updated_row.get("compacted_at") if updated_row else None
    final_ts_iso = _iso_ts(final_ts) or compacted_at_iso

    # Event-driven curation trigger (D033 §1): extract pending graph proposals from aged-out turns
    # in a detached background task so the second LLM call never blocks compaction or holds a savepoint.
    if isinstance(session, AsyncSession) and len(to_compact) >= 2:
        try:
            proj_row = (
                await session.execute(
                    text("SELECT project_uuid, created_by FROM conversations WHERE convo_uuid = :c"),
                    {"c": c_str},
                )
            ).mappings().first()
            if proj_row and proj_row.get("project_uuid"):
                bg_project_uuid = str(proj_row["project_uuid"])
                bg_user_uuid = str(proj_row["created_by"]) if proj_row.get("created_by") else None
                bg_messages = [dict(m) for m in to_compact]
                bg_watermark = _iso_ts(new_wm) or str(final_count)

                async def _bg_curate() -> None:
                    try:
                        from src.kc.modules.graph.curation import curate_from_compaction

                        async with SessionLocal() as cur_sess:
                            await curate_from_compaction(
                                cur_sess,
                                project_uuid=bg_project_uuid,
                                convo_uuid=c_str,
                                aged_out_messages=bg_messages,
                                watermark_iso=bg_watermark,
                                user_uuid=bg_user_uuid,
                                model=chat_model,
                            )
                            await cur_sess.commit()
                    except Exception as cur_exc:  # noqa: BLE001
                        logger.debug(
                            "Background compaction graph curation skipped (%s): %s",
                            c_str,
                            scrub_secrets(str(cur_exc)),
                        )

                post_turn_tasks.spawn(_bg_curate(), name=f"curate-compact-{c_str[:8]}")
        except Exception as cur_exc:  # noqa: BLE001
            logger.debug("Compaction graph curation skipped (%s): %s", c_str, scrub_secrets(str(cur_exc)))

    return {
        "compacted": True,
        "convo_uuid": c_str,
        "summary": final_summary,
        "newly_compacted_messages": len(to_compact),
        "compacted_message_count": final_count,
        "remaining_recent_messages": len(recent),
        "compacted_at": final_ts_iso,
    }


def format_conversation_memory_block(
    summary: str | None,
    recent_history: list[dict[str, Any]] | None,
    *,
    max_recent: int = 6,
    max_chars: int = 4500,
) -> str:
    """Render compacted rolling summary + recent turns into a compact `<conversation_memory>` block."""
    parts: list[str] = []
    if summary and summary.strip():
        parts.append(f"Compacted Summary of Earlier Turns:\n{summary.strip()}")

    recent = list(recent_history or [])[-int(max_recent) :] if int(max_recent) > 0 else []
    recent_lines: list[str] = []
    for item in recent:
        role = "User" if str(item.get("type") or item.get("role") or "user").lower() in ("human", "user") else "Assistant"
        snippet = " ".join(str(item.get("content") or "").split())
        if snippet:
            recent_lines.append(f"- {role}: {snippet[:450]}")

    if recent_lines:
        parts.append("Recent Turns:\n" + "\n".join(recent_lines))

    if not parts:
        return ""

    combined = "\n\n".join(parts).strip()
    if len(combined) > max_chars:
        combined = combined[: max_chars - 3].rstrip() + "..."
    return f"<conversation_memory>\n{combined}\n</conversation_memory>"
