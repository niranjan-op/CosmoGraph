"""Deterministic prose cleanup and deliverable sanitization for generated documents.

Operates on Markdown while preserving fenced code blocks, inline code, URLs,
and table delimiters verbatim.
"""
from __future__ import annotations

import re
from typing import Any

# Sections produced by internal research scaffolding that do not belong in an external deliverable.
_INTERNAL_SECTION_HEADINGS = {
    "evidence gaps",
    "conflicts",
    "open conflicts",
    "sources",
    "verified citations",
    "research metadata",
}

_REQ_HEADING_PREFIX_RE = re.compile(r"^(#{2,6}\s+)R\d+\s*[:\-–—]\s*", re.IGNORECASE)

# Chatbot opener / closer lines that leak LLM interaction framing.
_CHATBOT_LINE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\s*(?:sure|certainly|absolutely|of course)[,!.]?\s+(?:here\s+is|below\s+is)\b.*$", re.IGNORECASE),
    re.compile(r"^\s*(?:here\s+is|below\s+is)\s+(?:the|a|your)\s+(?:complete|comprehensive|detailed|draft|final|requested|updated)?\s*(?:document|report|srs|specification|proposal|summary|brief|overview)\b.*$", re.IGNORECASE),
    re.compile(r"^\s*(?:i\s+hope\s+this\s+helps|please\s+let\s+me\s+know|feel\s+free\s+to\s+(?:ask|reach\s+out)|if\s+you\s+would\s+like\s+me\s+to).*$", re.IGNORECASE),
    re.compile(r"^\s*in\s+conclusion,\s+this\s+(?:document|report|paper|specification)\s+has\s+(?:outlined|explored|provided|presented)\b.*$", re.IGNORECASE),
)

# Meta-quoting lead-ins ("According to the provided documents, ...") stripped at sentence start.
_META_QUOTE_LEADINS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(^|[.!?]\s+)(?:according\s+to|based\s+on|as\s+(?:stated|noted|described|outlined|detailed|mentioned|specified)\s+in)\s+"
        r"(?:the\s+)?(?:provided|uploaded|supplied|given|available|retrieved|source|referenced)\s+"
        r"(?:documents?|context|sources?|materials?|files?|passages?|excerpts?|evidence|documentation)\s*,\s*",
        re.IGNORECASE,
    ),
    re.compile(
        r"(^|[.!?]\s+)(?:the\s+)?(?:provided|uploaded|supplied|given|available|source)\s+"
        r"(?:documents?|context|sources?|materials?|files?|documentation)\s+"
        r"(?:state|states|indicate|indicates|note|notes|specify|specifies|describe|describes|mention|mentions|show|shows)\s+that\s+",
        re.IGNORECASE,
    ),
    re.compile(
        r"(^|[.!?]\s+)(?:it\s+is\s+(?:worth|important)\s+noting|it\s+should\s+be\s+noted|notably|importantly)\s+(?:that\s+)?,?\s*",
        re.IGNORECASE,
    ),
    re.compile(
        r"(^|[.!?]\s+)in\s+today['’]s\s+(?:fast-paced|rapidly\s+evolving|modern|digital)\s+(?:world|landscape|era|environment)\s*,\s*",
        re.IGNORECASE,
    ),
)

# Inline raw evidence-ID or page-citation parentheticals leaked from retrieval scaffolding.
_RAW_INLINE_EVIDENCE_RE = re.compile(
    r"\s*\((?:(?:see\s+)?(?:chunk_id|node_uuid|evidence_id|user_context)\s*[:=]?[^)]*|[A-Za-z0-9_\-. ]+\.(?:pdf|docx|md|txt|xlsx|csv)(?:,\s*p\.\s*\d+)?)\)",
    re.IGNORECASE,
)
_BRACKET_EVIDENCE_ID_RE = re.compile(
    r"\s*\[(?:user_context|chunk[_-]?[a-z0-9_-]+|ev-[a-z0-9_-]+|node[_-]?[a-z0-9_-]+)\]",
    re.IGNORECASE,
)

# High-signal AI cliché substitutions (word-boundary, case-preserving).
_CLICHE_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bdelve\s+into\b", re.IGNORECASE), "examine"),
    (re.compile(r"\bdelves\s+into\b", re.IGNORECASE), "examines"),
    (re.compile(r"\bdelving\s+into\b", re.IGNORECASE), "examining"),
    (re.compile(r"\bdelve\b", re.IGNORECASE), "examine"),
    (re.compile(r"\butilize\b", re.IGNORECASE), "use"),
    (re.compile(r"\butilizes\b", re.IGNORECASE), "uses"),
    (re.compile(r"\butilized\b", re.IGNORECASE), "used"),
    (re.compile(r"\butilizing\b", re.IGNORECASE), "using"),
    (re.compile(r"\bleveraging\b", re.IGNORECASE), "using"),
    (re.compile(r"\bleverages\b", re.IGNORECASE), "uses"),
    (re.compile(r"\bleveraged\b", re.IGNORECASE), "used"),
    (re.compile(r"\bleverage\b", re.IGNORECASE), "use"),
    (re.compile(r"\bseamlessly\b", re.IGNORECASE), "cleanly"),
    (re.compile(r"\bseamless\b", re.IGNORECASE), "smooth"),
    (re.compile(r"\bcutting-edge\b", re.IGNORECASE), "modern"),
    (re.compile(r"\bstate-of-the-art\b", re.IGNORECASE), "current"),
    (re.compile(r"\bcomprehensive\s+overview\b", re.IGNORECASE), "overview"),
    (re.compile(r"\bpivotal\s+role\b", re.IGNORECASE), "key role"),
    (re.compile(r"\bcrucial\s+role\b", re.IGNORECASE), "key role"),
    (re.compile(r"\bholistic\s+approach\b", re.IGNORECASE), "complete approach"),
    (re.compile(r"\bfostering\b", re.IGNORECASE), "supporting"),
    (re.compile(r"\bfoster\b", re.IGNORECASE), "support"),
    (re.compile(r"\bbolster\b", re.IGNORECASE), "strengthen"),
    (re.compile(r"\bbolsters\b", re.IGNORECASE), "strengthens"),
    (re.compile(r"\bspearhead\b", re.IGNORECASE), "lead"),
    (re.compile(r"\bembark\s+on\b", re.IGNORECASE), "begin"),
    (re.compile(r"\btapestry\s+of\s+", re.IGNORECASE), ""),
    (re.compile(r"\bin\s+order\s+to\b", re.IGNORECASE), "to"),
    (re.compile(r"\ba\s+myriad\s+of\b", re.IGNORECASE), "many"),
    (re.compile(r"\bmyriad\s+of\b", re.IGNORECASE), "many"),
)

_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")
_INLINE_CODE_OR_URL_RE = re.compile(r"(`[^`]+`|https?://\S+)")


def infer_document_genre(
    question: str,
    title: str = "",
    clarifications: list[dict[str, Any]] | None = None,
) -> str:
    """Infer a concrete document genre blueprint from the prompt, title, and clarifications."""
    parts = [question or "", title or ""]
    for item in clarifications or []:
        if isinstance(item, dict):
            parts.append(str(item.get("question") or ""))
            parts.append(str(item.get("answer") or ""))
    blob = " ".join(parts).lower()

    if re.search(r"\b(srs|software\s+requirements?\s+spec|ieee\s*830|iso\s*/?\s*iec\s*/?\s*ieee\s*29148)\b", blob):
        return "Software Requirements Specification (SRS)"
    if re.search(r"\b(prd|product\s+requirements?\s+doc)\b", blob):
        return "Product Requirements Document (PRD)"
    if re.search(r"\b(tdd|technical\s+design|system\s+design|architecture\s+(?:doc|spec|blueprint)|rfc|adr)\b", blob):
        return "Technical Design Specification"
    if re.search(r"\b(sop|standard\s+operating\s+procedure|runbook|playbook|operations?\s+manual)\b", blob):
        return "Standard Operating Procedure"
    if re.search(r"\b(proposal|grant|rfp|pitch|project\s+charter|statement\s+of\s+work|sow)\b", blob):
        return "Project Proposal"
    if re.search(r"\b(executive\s+(?:brief|summary|memo)|board\s+memo|briefing\s+note|decision\s+memo)\b", blob):
        return "Executive Brief"
    if re.search(r"\b(literature\s+review|research\s+paper|academic\s+paper|white\s*paper|manuscript|thesis)\b", blob):
        return "Research Paper"
    if re.search(r"\b(test\s+plan|qa\s+plan|verification\s+plan|validation\s+plan)\b", blob):
        return "Test and Verification Plan"
    return "Technical Report"


def clean_document_title(raw_title: str, *, fallback: str = "Technical Report") -> str:
    """Strip prompt-style framing ('Create an SRS for ...') from a document title."""
    title = " ".join((raw_title or "").split()).strip().strip("#").strip()
    if not title:
        return fallback
    title = re.sub(
        r"^(?:please\s+)?(?:create|write|draft|generate|prepare|produce|compile|make|build)\s+(?:(?:an|a|the)\s+)?",
        "",
        title,
        flags=re.IGNORECASE,
    ).strip()
    title = re.sub(r"^deep\s+research\s+report\s*[:\-–—]\s*", "", title, flags=re.IGNORECASE).strip()
    title = title.rstrip("?.!")
    if not title or title.lower() in ("deep research report", "research report"):
        return fallback
    return title[0].upper() + title[1:]


def strip_internal_report_sections(markdown: str) -> str:
    """Remove internal research sections (`Evidence Gaps`, `Conflicts`, `Sources`) and `R1:` prefixes."""
    if not markdown or not markdown.strip():
        return ""
    lines = markdown.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    in_fence = False
    skip_until_level: int | None = None

    for line in lines:
        if _FENCE_RE.match(line):
            if skip_until_level is None:
                in_fence = not in_fence
                out.append(line)
            else:
                in_fence = not in_fence
            continue

        if not in_fence:
            heading_match = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", line)
            if heading_match:
                level = len(heading_match.group(1))
                heading_text = heading_match.group(2).strip()
                norm_heading = re.sub(r"\s*\(\d+\)\s*$", "", heading_text).strip().lower()
                if skip_until_level is not None and level <= skip_until_level:
                    skip_until_level = None
                if norm_heading in _INTERNAL_SECTION_HEADINGS:
                    skip_until_level = level
                    continue
                if skip_until_level is None:
                    line = _REQ_HEADING_PREFIX_RE.sub(r"\1", line)

        if skip_until_level is not None:
            continue
        out.append(line)

    return _collapse_blank_lines("\n".join(out))


def _match_case(template: str, replacement: str) -> str:
    if not replacement:
        return ""
    if template.isupper() and len(template) > 1:
        return replacement.upper()
    if template[:1].isupper():
        return replacement[0].upper() + replacement[1:]
    return replacement


def _clean_prose_segment(segment: str) -> str:
    text = _RAW_INLINE_EVIDENCE_RE.sub("", segment)
    text = _BRACKET_EVIDENCE_ID_RE.sub("", text)

    for pattern in _META_QUOTE_LEADINS:
        def _strip_leadin(m: re.Match[str]) -> str:
            return m.group(1)

        text = pattern.sub(_strip_leadin, text)

    for pattern, repl in _CLICHE_REPLACEMENTS:
        text = pattern.sub(lambda m, r=repl: _match_case(m.group(0), r), text)

    # Capitalize the first alphabetic char after stripping a sentence-initial lead-in.
    text = re.sub(
        r"(^|[.!?]\s+)([a-z])",
        lambda m: m.group(1) + m.group(2).upper(),
        text,
    )
    # Clean stray double spaces or spaces before punctuation.
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    return text


def _clean_line_preserving_code(line: str) -> str:
    parts = _INLINE_CODE_OR_URL_RE.split(line)
    cleaned: list[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            cleaned.append(part)
        else:
            cleaned.append(_clean_prose_segment(part))
    return "".join(cleaned)


def _collapse_blank_lines(text: str) -> str:
    lines = text.split("\n")
    compact: list[str] = []
    blank_run = 0
    for line in lines:
        if line.strip() == "":
            blank_run += 1
            if blank_run <= 1:
                compact.append("")
        else:
            blank_run = 0
            compact.append(line.rstrip())
    return "\n".join(compact).strip()


def deslop_markdown(markdown: str) -> str:
    """Deterministically remove AI writing patterns, chatbot framing, and meta-quoting from Markdown."""
    if not markdown or not markdown.strip():
        return ""
    lines = markdown.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    in_fence = False

    for line in lines:
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence or _TABLE_SEP_RE.match(line):
            out.append(line)
            continue

        stripped = line.strip()
        if not stripped:
            out.append("")
            continue
        if any(pat.match(stripped) for pat in _CHATBOT_LINE_PATTERNS):
            continue

        # Preserve leading indentation and Markdown prefix (heading, list marker, blockquote, table pipe).
        prefix_match = re.match(r"^(\s*(?:#{1,6}\s+|[-*+]\s+|\d+\.\s+|>\s*))(.*)$", line)
        if prefix_match:
            prefix, rest = prefix_match.group(1), prefix_match.group(2)
            if prefix.lstrip().startswith("#"):
                line = _REQ_HEADING_PREFIX_RE.sub(r"\1", f"{prefix}{_clean_line_preserving_code(rest)}")
            else:
                line = f"{prefix}{_clean_line_preserving_code(rest)}"
        elif stripped.startswith("|") and stripped.endswith("|"):
            cells = line.split("|")
            cleaned_cells = [
                cell if i in (0, len(cells) - 1) else f" {_clean_line_preserving_code(cell.strip())} "
                for i, cell in enumerate(cells)
            ]
            line = "|".join(cleaned_cells)
        else:
            line = _clean_line_preserving_code(line)

        out.append(line)

    return _collapse_blank_lines("\n".join(out))
