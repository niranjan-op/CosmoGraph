"""Generate concise 1-sentence document descriptions at ingestion time using the light model tier (D029 §8)."""
from __future__ import annotations

import logging
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from src.kc.core.llm import scrub_secrets
from src.kc.core.models import (
    active_managed_set,
    ainvoke_metered,
    build_chat_model,
    message_text,
    resolve_model,
)
from src.kc.modules.usage.budget import AppShutdownError, reserve_managed_llm_call

logger = logging.getLogger(__name__)

DESCRIBE_SYSTEM_PROMPT = (
    "Write one sentence (at most 30 words) summarizing what this document is about. "
    "Return plain text only: no markdown, no bullet points, no quotes, and no preamble."
)

MAX_EXCERPT_CHARS = 3000
MAX_DESCRIPTION_CHARS = 300


def _collect_excerpt(chunks: list[dict[str, Any]], max_chars: int = MAX_EXCERPT_CHARS) -> str:
    parts: list[str] = []
    used = 0
    for chunk in chunks:
        txt = str(chunk.get("text") or "").strip()
        if not txt:
            continue
        remaining = max_chars - used
        if remaining <= 0:
            break
        piece = txt[:remaining]
        parts.append(piece)
        used += len(piece) + 1
    return "\n".join(parts)


async def describe_document(
    filename: str,
    chunks: list[dict[str, Any]],
    *,
    fallback: str,
) -> str:
    """Generate a concise 1-sentence description for a parsed document, falling back on error."""
    excerpt = _collect_excerpt(chunks)
    if not excerpt:
        return fallback

    try:
        spec = resolve_model(tier="light", set_name=active_managed_set())
        model = build_chat_model(spec, max_output_tokens=120, reasoning=False)
        prompt = f"Filename: {filename}\n\nDocument excerpt:\n{excerpt}"
        await reserve_managed_llm_call(None)  # managed key: count against the global daily budget
        msg = await ainvoke_metered(
            model,
            [
                SystemMessage(content=DESCRIBE_SYSTEM_PROMPT),
                HumanMessage(content=prompt),
            ],
            session=None,
        )
        raw = message_text(msg).strip()
        first_line = next((ln.strip() for ln in raw.splitlines() if ln.strip()), "")
        cleaned = " ".join(first_line.split()).strip().strip('"').strip("'")
        if not cleaned:
            return fallback
        return cleaned[:MAX_DESCRIPTION_CHARS]
    except AppShutdownError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("Document description fallback for %s: %s", filename, scrub_secrets(str(exc)))
        return fallback
