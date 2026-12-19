"""Concise automatic conversation title generation using a cheap 1B/small LLM with graceful fallback."""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from src.kc.core.llm import scrub_secrets
from src.kc.core.models import (
    active_managed_set,
    ainvoke_metered,
    build_chat_model,
    chat_model_for_request,
    message_text,
    resolve_model,
)
from src.kc.modules.usage.budget import AppShutdownError, reserve_managed_llm_call

logger = logging.getLogger(__name__)

MAX_TITLE_WORDS = 4

TITLE_SYSTEM_PROMPT = (
    "Generate a concise, clear title summarizing the user's conversation or project topic. "
    "Aim for 3 words most of the time (2 to 3 words preferred), and strictly NEVER exceed 4 words. "
    "Return ONLY the plain title text: no quotes, no markdown formatting, no bullet points, "
    "no emojis, no leading labels like 'Title:', and no trailing period."
)

_DEFAULT_TITLES = frozenset(
    {
        "",
        "new conversation",
        "new chat",
        "untitled",
        "untitled conversation",
        "untitled chat",
        "new thread",
        "new canvas idea",
        "discovery canvas",
        "canvas session",
        "canvas chat",
    }
)

_CANVAS_PLACEHOLDER_TITLE_RE = re.compile(
    r"^(?:"
    r"discovery\s+canvas(?:\s*[-–—:].*)?"
    r"|canvas\s+chat\s+\d+"
    r"|.+\s*[-–—]\s*chat\s+\d+"
    r"|new\s+canvas\s+idea(?:\s*\(cont\.?\))?"
    r")$",
    re.IGNORECASE,
)

_LABEL_PREFIX_RE = re.compile(
    r"^(?:chat\s+title|conversation\s+title|title|subject|topic)\s*[:\-–—]\s*",
    re.IGNORECASE,
)
_MARKDOWN_STRIP_RE = re.compile(r"[*_`~#>\[\]]+")
_TRAILING_PUNCT_RE = re.compile(r"[\s.:;!?,\-–—]+$")
_LEADING_PUNCT_RE = re.compile(r"^[\s\"'“”‘’`\-–—•·*#]+")
_TRAILING_QUOTES_RE = re.compile(r"[\"'“”‘’`]+$")


def is_default_conversation_title(title: str | None, first_query: str | None = None) -> bool:
    """Return True if `title` is still a default placeholder or a raw truncated copy of `first_query`."""
    clean_title = " ".join((title or "").strip().split())
    lowered = clean_title.lower()
    if lowered in _DEFAULT_TITLES or _CANVAS_PLACEHOLDER_TITLE_RE.match(clean_title):
        return True

    if first_query:
        norm_query = " ".join(first_query.strip().split())
        if not norm_query:
            return False
        stripped_title = clean_title.rstrip(".… ").strip()
        if not stripped_title:
            return True
        lower_query = norm_query.lower()
        lower_stripped = stripped_title.lower()
        # Matches exact prompt or frontend truncation (e.g. first 40-80 chars + "..." / "…")
        if lower_query == lower_stripped:
            return True
        if len(lower_stripped) >= 12 and lower_query.startswith(lower_stripped):
            return True
    return False


def _fallback_title_from_query(query: str) -> str:
    cleaned = " ".join((query or "").strip().split())
    cleaned = _MARKDOWN_STRIP_RE.sub("", cleaned)
    cleaned = _LEADING_PUNCT_RE.sub("", cleaned)
    cleaned = _TRAILING_PUNCT_RE.sub("", cleaned).strip()
    if not cleaned:
        return "New conversation"
    words = cleaned.split()
    if len(words) > MAX_TITLE_WORDS:
        candidate = " ".join(words[:MAX_TITLE_WORDS])
    else:
        candidate = cleaned
    if len(candidate) > 56:
        candidate = candidate[:56].rsplit(" ", 1)[0].strip() or candidate[:56].strip()
    candidate = _TRAILING_PUNCT_RE.sub("", candidate).strip()
    if not candidate:
        return "New conversation"
    first_word = candidate.split()[0]
    if any(ch.isupper() for ch in first_word):
        return candidate
    return candidate[0].upper() + candidate[1:]


def sanitize_chat_title(raw: str | None, fallback_query: str) -> str:
    """Clean raw LLM output into a concise title (3 words preferred, 4 words max) without quotes or markdown."""
    text_in = (raw or "").strip()
    if not text_in:
        return _fallback_title_from_query(fallback_query)

    # Take first non-empty line
    first_line = next((ln.strip() for ln in text_in.splitlines() if ln.strip()), "")
    if not first_line:
        return _fallback_title_from_query(fallback_query)

    cleaned = _LABEL_PREFIX_RE.sub("", first_line).strip()
    cleaned = _MARKDOWN_STRIP_RE.sub("", cleaned)
    cleaned = _LEADING_PUNCT_RE.sub("", cleaned)
    cleaned = _TRAILING_QUOTES_RE.sub("", cleaned)
    cleaned = _TRAILING_PUNCT_RE.sub("", cleaned)
    cleaned = _TRAILING_QUOTES_RE.sub("", cleaned)
    cleaned = " ".join(cleaned.split()).strip()

    if not cleaned:
        return _fallback_title_from_query(fallback_query)

    words = cleaned.split()
    if len(words) > MAX_TITLE_WORDS:
        cleaned = " ".join(words[:MAX_TITLE_WORDS])
    if len(cleaned) > 64:
        cleaned = cleaned[:64].rsplit(" ", 1)[0].strip() or cleaned[:64].strip()
    cleaned = _TRAILING_PUNCT_RE.sub("", cleaned).strip()

    if len(cleaned) < 2:
        return _fallback_title_from_query(fallback_query)
    first_word = cleaned.split()[0]
    if any(ch.isupper() for ch in first_word):
        return cleaned
    return cleaned[0].upper() + cleaned[1:]


async def generate_conversation_title(
    *,
    user_query: str,
    assistant_answer: str | None = None,
    model: BaseChatModel | None = None,
    mode: Literal["managed", "byok"] = "managed",
    byok_api_key: str | None = None,
    base_url: str | None = None,
    timeout_seconds: float = 8.0,
) -> str:
    """Generate a concise title (3 words preferred, 4 words max) via the light model tier, falling back gracefully.

    Never raises: any API, 402/429, timeout, or shutdown error degrades cleanly to a deterministic
    sanitized title derived from `user_query`.
    """
    clean_query = (user_query or "").strip()
    if not clean_query:
        return "New conversation"

    try:
        if model is not None:
            chat_model = model
        elif mode == "byok":
            chat_model, _ = chat_model_for_request(
                mode="byok",
                model=None,
                byok_api_key=byok_api_key,
                base_url=base_url,
                tier="light",
                max_output_tokens=28,
                reasoning=False,
            )
        else:
            spec = resolve_model(tier="light", set_name=active_managed_set())
            chat_model = build_chat_model(spec, max_output_tokens=28, reasoning=False)
    except AppShutdownError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("Title generator model unavailable (%s)", scrub_secrets(str(exc)))
        return ""

    snippet = (assistant_answer or "").strip()[:360]
    prompt_text = f"User prompt: {clean_query[:600]}"
    if snippet:
        prompt_text += f"\nAssistant reply excerpt: {snippet}"

    try:
        if model is None and mode != "byok":
            await reserve_managed_llm_call(None)  # managed key: count against the global daily budget
        msg = await asyncio.wait_for(
            ainvoke_metered(
                chat_model,
                [
                    SystemMessage(content=TITLE_SYSTEM_PROMPT),
                    HumanMessage(content=prompt_text),
                ],
                session=None,
            ),
            timeout=timeout_seconds,
        )
        raw_title = message_text(msg).strip()
        if raw_title:
            return sanitize_chat_title(raw_title, clean_query)
    except AppShutdownError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("Chat title model failed (%s)", scrub_secrets(str(exc)))

    return ""
