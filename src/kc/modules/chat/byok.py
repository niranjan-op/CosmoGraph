"""BYOK provider host allowlisting and configuration errors (D019, T092)."""
from __future__ import annotations

from urllib.parse import urlparse

ALLOWED_LLM_HOSTS: frozenset[str] = frozenset(
    {
        "generativelanguage.googleapis.com",
        "aiplatform.googleapis.com",
        "openrouter.ai",
    }
)


class BYOKConfigurationError(ValueError):
    """Raised when BYOK mode is missing a user API key or specifies a disallowed provider host."""


def validate_llm_base_url(base_url: str | None) -> str | None:
    """Validate optional custom LLM base_url against HTTPS and the provider allowlist."""
    if base_url is None:
        return None
    clean = base_url.strip()
    if not clean:
        return None
    parsed = urlparse(clean)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host not in ALLOWED_LLM_HOSTS:
        raise BYOKConfigurationError(
            f"Disallowed BYOK provider host {host!r}. Allowed hosts: {sorted(ALLOWED_LLM_HOSTS)}"
        )
    return clean.rstrip("/")
