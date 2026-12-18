"""SSRF-protected web page fetcher with private-IP blocking, 5 MB byte cap, timeout, and HTML sanitization (D020, T094, T102)."""
from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from html.parser import HTMLParser
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

import httpx

_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_WHITESPACE_RE = re.compile(r"\s+")
_PUBLIC_URL_RE = re.compile(r"https?://[^\s<>\"'\]]+", re.IGNORECASE)
_HTTP_STATUS_RE = re.compile(r"\bHTTP\s+(\d{3})\b", re.IGNORECASE)
_TRAILING_HEX_SLUG_RE = re.compile(r"(?:^|-)([0-9a-f]{8,})$", re.IGNORECASE)


class _SafeTextHTMLParser(HTMLParser):
    """Stdlib HTML parser that skips script/style/noscript/svg/template subtrees and extracts title + body text."""

    _SKIP_TAGS = frozenset({"script", "style", "noscript", "svg", "template"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        if low in self._SKIP_TAGS:
            self._skip_depth += 1
        elif low == "title" and self._skip_depth == 0:
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if low in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif low == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
        self.text_parts.append(data)


class SSRFBlockedError(ValueError):
    """Raised when a URL resolves to a blocked/private/loopback/link-local IP or uses a forbidden scheme."""


class WebFetchError(ValueError):
    """Raised when fetching a public URL fails due to HTTP status or payload constraints."""

    def __init__(self, message: str, *, url: str = "", status_code: int | None = None) -> None:
        super().__init__(message)
        self.url = url
        self.status_code = status_code


def extract_explicit_urls(text_in: str, limit: int = 2) -> list[str]:
    """Extract up to `limit` distinct HTTP(S) URLs mentioned directly in text."""
    urls: list[str] = []
    seen: set[str] = set()
    for match in _PUBLIC_URL_RE.findall(text_in or ""):
        cleaned = match.rstrip(".,;:!?")
        while cleaned.endswith(")") and cleaned.count(")") > cleaned.count("("):
            cleaned = cleaned[:-1]
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            urls.append(cleaned)
            if len(urls) >= limit:
                break
    return urls


def extract_url_topic_hint(url: str) -> str:
    """Derive a clean keyword search phrase from a URL path slug when direct fetching is blocked."""
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return ""
    segments = [unquote(seg).strip() for seg in (parsed.path or "").split("/") if seg.strip()]
    # Skip author handles like @user and short numeric IDs; take the longest descriptive slug.
    descriptive = [
        seg for seg in segments
        if not seg.startswith("@") and not seg.isdigit() and len(seg) > 3
    ]
    target = max(descriptive, key=len, default="")
    if not target:
        return ""
    # Drop trailing short hash IDs common on Medium/Substack/blog URLs (e.g. -a79f1d1aa556)
    target = _TRAILING_HEX_SLUG_RE.sub("", target)
    target = re.sub(r"\.[a-z0-9]{1,5}$", "", target, flags=re.IGNORECASE)
    words = [w for w in re.split(r"[-_+.]+", target) if w]
    return " ".join(words)[:120]


def build_web_fetch_failure_payload(url: str, exc: Exception) -> dict[str, Any]:
    """Classify a failed web_fetch error into structured guidance so the LLM switches strategy."""
    raw_err = str(exc).strip() or type(exc).__name__
    status_code = exc.status_code if isinstance(exc, WebFetchError) else None
    if status_code is None:
        match = _HTTP_STATUS_RE.search(raw_err)
        if match:
            status_code = int(match.group(1))

    if isinstance(exc, SSRFBlockedError):
        error_kind = "ssrf_blocked"
    elif isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        error_kind = "timeout"
    elif status_code in (401, 403):
        error_kind = "access_blocked"
    elif status_code in (404, 410):
        error_kind = "not_found"
    elif status_code == 429:
        error_kind = "rate_limited"
    else:
        error_kind = "fetch_failed"

    topic_hint = extract_url_topic_hint(url)
    host = urlparse(url.strip()).netloc.lower()

    if error_kind == "access_blocked":
        next_step = (
            f"Access blocked ({status_code}) by {host or 'target host'} (bot protection, login, or paywall). "
            "Do NOT retry web_fetch on this URL. Switch methods: run web_search using "
            + (f"'{topic_hint}' " if topic_hint else "the article title/author/keywords ")
            + "to find accessible summaries, mirrors, or official docs, or inform the user the URL cannot "
            "be fetched automatically and ask them to paste or upload the text."
        )
    elif error_kind == "not_found":
        next_step = (
            f"Page not found (HTTP {status_code}). Do NOT retry this exact URL; use web_search to locate "
            "the updated or canonical page."
        )
    elif error_kind == "rate_limited":
        next_step = (
            "Rate-limited (HTTP 429). Switch to web_search or another non-rate-limited URL instead of retrying immediately."
        )
    elif error_kind == "ssrf_blocked":
        next_step = "URL blocked by security policy (non-public or invalid address). Do not retry this URL."
    elif error_kind == "timeout":
        next_step = (
            "Request timed out. You may try one alternative URL from web_search or summarize from other sources."
        )
    else:
        next_step = (
            "Direct fetch failed. Do NOT invent page contents; pivot to web_search for alternative accessible sources "
            "or report to the user that the URL could not be read."
        )

    payload: dict[str, Any] = {
        "error": raw_err,
        "url": url,
        "accessible": False,
        "error_kind": error_kind,
        "retry_recommended": error_kind == "timeout",
        "next_step": next_step,
    }
    if status_code is not None:
        payload["http_status"] = status_code
    if topic_hint:
        payload["suggested_search_query"] = topic_hint
    return payload


def is_ip_blocked(ip_str: str) -> bool:
    """Return True if `ip_str` is private, loopback, link-local, multicast, unspecified, reserved, or CGNAT."""
    try:
        ip = ipaddress.ip_address(ip_str.split("%", 1)[0])
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_unspecified
        or ip.is_reserved
    ):
        return True
    return bool(isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT_NET)


async def resolve_and_validate_url(url: str) -> tuple[str, list[str]]:
    """Validate HTTP(S) scheme, disallow local hosts, resolve DNS IPs, and reject any non-public IP."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise SSRFBlockedError(f"Unsupported URL scheme: {parsed.scheme!r}")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise SSRFBlockedError("URL is missing a hostname")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise SSRFBlockedError(f"Blocked internal hostname: {host!r}")

    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    # Fast check if host is already a literal IP
    try:
        literal_ip = ipaddress.ip_address(host)
        if is_ip_blocked(str(literal_ip)):
            raise SSRFBlockedError(f"Blocked non-public IP literal: {literal_ip}")
        return url, [str(literal_ip)]
    except ValueError:
        pass

    try:
        addr_info = await asyncio.to_thread(
            socket.getaddrinfo,
            host,
            port,
            socket.AF_UNSPEC,
            socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise SSRFBlockedError(f"Could not resolve hostname {host!r}: {exc}") from exc

    resolved_ips: list[str] = []
    for _, _, _, _, sockaddr in addr_info:
        ip_str = str(sockaddr[0])
        if is_ip_blocked(ip_str):
            raise SSRFBlockedError(f"Blocked non-public resolved IP {ip_str} for host {host!r}")
        if ip_str not in resolved_ips:
            resolved_ips.append(ip_str)

    if not resolved_ips:
        raise SSRFBlockedError(f"No public IP addresses resolved for {host!r}")
    return url, resolved_ips


def sanitize_and_wrap_html(raw_html: str, source_url: str, max_chars: int = 12_000) -> str:
    """Parse HTML safely via stdlib `HTMLParser`, neutralize closing delimiters, and wrap untrusted text."""
    parser = _SafeTextHTMLParser()
    parser.feed(raw_html or "")
    parser.close()
    collapsed = _WHITESPACE_RE.sub(" ", " ".join(parser.text_parts)).strip()
    # Neutralize boundary tags AFTER entity decoding so `&lt;/untrusted_web_content&gt;` cannot break out.
    collapsed = re.sub(r"</?\s*untrusted_web_content\b[^>]*>", "", collapsed, flags=re.IGNORECASE)
    if len(collapsed) > max_chars:
        collapsed = collapsed[:max_chars].rstrip() + "..."
    safe_url = source_url.replace('"', "%22").replace("<", "").replace(">", "")
    return f'<untrusted_web_content source_url="{safe_url}">\n{collapsed}\n</untrusted_web_content>'


def _extract_html_title(raw_html: str) -> str:
    parser = _SafeTextHTMLParser()
    parser.feed(raw_html or "")
    parser.close()
    cleaned = _WHITESPACE_RE.sub(" ", " ".join(parser.title_parts)).strip()
    return cleaned[:160]


async def fetch_safe_page(
    url: str,
    *,
    max_bytes: int = 5_000_000,
    timeout_s: float = 12.0,
    max_redirects: int = 5,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Fetch a public HTTP(S) page safely:
    - Validates DNS/IP on initial URL and every redirect hop (`follow_redirects=False`).
    - Streams response body and aborts if total bytes exceed `max_bytes` (default 5 MB).
    - Sanitizes HTML and wraps output in `<untrusted_web_content>` tags.
    """
    current_url = url.strip()
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,text/plain;q=0.8,*/*;q=0.5",
        "Accept-Language": "en-US,en;q=0.9",
    }

    async with httpx.AsyncClient(
        follow_redirects=False,
        timeout=timeout_s,
        transport=transport,
    ) as client:
        for hop in range(max_redirects + 1):
            await resolve_and_validate_url(current_url)
            async with client.stream("GET", current_url, headers=headers) as resp:
                if 300 <= resp.status_code < 400:
                    location = resp.headers.get("location")
                    if not location:
                        raise SSRFBlockedError(f"Redirect ({resp.status_code}) missing Location header")
                    if hop >= max_redirects:
                        raise SSRFBlockedError(f"Exceeded max redirects ({max_redirects})")
                    current_url = urljoin(current_url, location)
                    continue

                if resp.status_code >= 400:
                    raise WebFetchError(
                        f"HTTP {resp.status_code} ({resp.reason_phrase or 'Error'}) fetching {current_url}",
                        url=current_url,
                        status_code=int(resp.status_code),
                    )

                content_length = resp.headers.get("content-length")
                if content_length and content_length.isdigit() and int(content_length) > max_bytes:
                    raise WebFetchError(
                        f"Response Content-Length ({content_length}) exceeds max_bytes ({max_bytes})",
                        url=current_url,
                    )

                buf = bytearray()
                async for chunk in resp.aiter_bytes():
                    buf.extend(chunk)
                    if len(buf) > max_bytes:
                        raise WebFetchError(
                            f"Response body exceeded max_bytes ({max_bytes})",
                            url=current_url,
                        )

                charset = resp.encoding or "utf-8"
                decoded = bytes(buf).decode(charset, errors="replace")
                return {
                    "url": current_url,
                    "title": _extract_html_title(decoded) or current_url,
                    "status_code": resp.status_code,
                    "bytes_read": len(buf),
                    "content": sanitize_and_wrap_html(decoded, current_url),
                }

    raise SSRFBlockedError("Exceeded maximum redirects")
