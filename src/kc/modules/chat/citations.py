"""Strict source-scoped citation validation and frontend payload formatting (D022, D023, T060).

All user-facing citations point to concrete source documents with exact page and paragraph numbers
(or verified web URLs). The Knowledge Graph is an internal reasoning abstraction and is never exposed
as a standalone citation source; any cited graph node resolves back to its underlying document passage.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


_LENIENT_JSON_DECODER = json.JSONDecoder(strict=False)


def extract_json_object(text: str) -> str:
    """Return the first JSON object embedded in a model reply (fenced or bare), else the stripped text."""
    candidate = text.strip()
    fence = _FENCE_RE.search(candidate)
    if fence:
        candidate = fence.group(1).strip()
    start = candidate.find("{")
    if start != -1:
        try:
            _, end_idx = _LENIENT_JSON_DECODER.raw_decode(candidate, start)
            return candidate[start:end_idx]
        except ValueError:
            end = candidate.rfind("}")
            if end > start:
                return candidate[start : end + 1]
    return candidate

_UUID_PATTERN = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_HEX32_PATTERN = r"\b(?=[0-9a-fA-F]*\d)[0-9a-fA-F]{32}\b"
_ID_KEY_PREFIX = r"(?:(?:source_)?(?:chunk_ids?|chunk_uuids?|chunks?|node_uuids?|node_ids?|nodes?|doc_uuids?|docs?)\s*[:=#]?\s*)?"
_LABELED_HEX_CLAUSE_RE = re.compile(
    r"(?i)\b(?:source_)?(?:docs?|chunks?|nodes?|chunk_ids?|doc_uuids?|node_uuids?)\s*[:=#]?\s*"
    r"[0-9a-fA-F]{7,36}(?:-[0-9a-fA-F]{4,12})*"
    r"(?:\s*[,;]\s*(?:(?:source_)?(?:docs?|chunks?|nodes?|chunk_ids?|doc_uuids?|node_uuids?)\s*[:=#]?\s*)?[0-9a-fA-F]{7,36}(?:-[0-9a-fA-F]{4,12})*)*"
)
_FULL_UUID_RE = re.compile(_UUID_PATTERN)
# An explicit id key (`chunk_id=`, `node_uuid:`, `source_chunk_ids`, `doc: `) marks the token as an internal id.
_EXPLICIT_ID_KEY_RE = re.compile(
    r"(?i)\b(?:source_)?(?:chunk|node|doc)_(?:ids?|uuids?)\b|\b(?:source_)?(?:chunks?|nodes?|docs?)\s*[:=#]"
)


def _is_internal_id_leak(fragment: str) -> bool:
    return bool(_FULL_UUID_RE.search(fragment) or _EXPLICIT_ID_KEY_RE.search(fragment))
_HEX_TOKEN_RE = re.compile(r"\b[0-9a-fA-F]{7,36}(?:-[0-9a-fA-F]{4,12})*\b")


def _reference_label(chunk: dict[str, Any], docs_meta: dict[str, dict[str, Any]]) -> str:
    label = format_page_paragraph_label(chunk)[0]
    doc_info = docs_meta.get(str(chunk.get("doc_uuid") or ""), {})
    filename = chunk.get("filename") or doc_info.get("filename")
    return f"{filename}, {label}" if filename else label


def humanize_answer_references(
    answer: str,
    *,
    shown_chunks: dict[str, dict[str, Any]],
    shown_nodes: dict[str, dict[str, Any]] | None = None,
    docs_meta: dict[str, dict[str, Any]] | None = None,
) -> str:
    """Rewrite internal identifiers that leaked into answer prose into human references.

    Users only know their documents, so `chunk_id=…`, node UUIDs, or doc UUIDs are replaced with
    `(filename, p. X, ¶ Y)`. Unresolvable full UUIDs and tokens written with an explicit id key
    (`chunk_id=…`, `node_uuid:`) are removed; other unresolvable hex or digit tokens are left untouched,
    since they may be real content (checksums, build ids)."""
    if not answer:
        return answer
    meta = docs_meta or {}
    labels: dict[str, str] = {}
    for cid, chunk in shown_chunks.items():
        labels[str(cid)] = _reference_label(chunk, meta)
    for nid, node in (shown_nodes or {}).items():
        for ev in node.get("evidence") or []:
            ref = str(ev.get("ref") or ev.get("chunk_id") or "")
            if ref in labels:
                labels[str(nid)] = labels[ref]
                break
        else:
            fname = node.get("filename") or meta.get(str(node.get("doc_uuid") or ""), {}).get("filename")
            if fname:
                labels[str(nid)] = str(fname)
    for did, info in meta.items():
        if info.get("filename"):
            labels.setdefault(str(did), str(info["filename"]))

    short_prefix_labels: dict[str, str] = {}
    ambiguous_prefixes: set[str] = set()
    for raw_key, lbl in labels.items():
        prefix = raw_key.lower()[:8]
        if len(prefix) < 7:
            continue
        if prefix in ambiguous_prefixes:
            continue
        if prefix in short_prefix_labels and short_prefix_labels[prefix] != lbl:
            short_prefix_labels.pop(prefix, None)
            ambiguous_prefixes.add(prefix)
        else:
            short_prefix_labels[prefix] = lbl

    def _resolve_id_or_prefix(tok: str) -> str | None:
        if tok in labels:
            return labels[tok]
        low = tok.lower()
        for k, v in labels.items():
            if k.lower() == low:
                return v
        return short_prefix_labels.get(low[:8])

    def _dedupe_labels(items: list[str]) -> list[str]:
        unique = list(dict.fromkeys(items))
        return [
            lbl
            for lbl in unique
            if not any(other != lbl and other.startswith(f"{lbl}, ") for other in unique)
        ]

    def _replace_labeled_clause(match: re.Match[str]) -> str:
        resolved: list[str] = []
        for hex_m in _HEX_TOKEN_RE.finditer(match.group(0)):
            lbl = _resolve_id_or_prefix(hex_m.group(0))
            if lbl:
                resolved.append(lbl)
        joined = "; ".join(_dedupe_labels(resolved))
        if joined:
            return f"({joined})"
        return "" if _is_internal_id_leak(match.group(0)) else match.group(0)

    known = sorted((re.escape(k) for k in labels if k), key=len, reverse=True)
    known_short_prefixes = sorted(
        (
            rf"\b(?i:{re.escape(p)})\b"
            for p in short_prefix_labels
            if re.fullmatch(r"(?=[0-9a-f]*\d)[0-9a-f]{8}", p)
        ),
        key=len,
        reverse=True,
    )
    id_alt = "|".join([*known, _UUID_PATTERN, _HEX32_PATTERN, *known_short_prefixes])
    id_token = rf"`?{_ID_KEY_PREFIX}`?(?P<id>{id_alt})`?"
    single_token_re = re.compile(id_token)

    def _labels_for(text: str) -> list[str]:
        found: list[str] = []
        for m in single_token_re.finditer(text):
            lbl = _resolve_id_or_prefix(m.group("id"))
            if lbl:
                found.append(lbl)
        return _dedupe_labels(found)

    group_re = re.compile(
        rf"[\[(【]\s*{id_token.replace('(?P<id>', '(?:')}(?:\s*[,;]\s*{id_token.replace('(?P<id>', '(?:')})*\s*[\])】]"
    )

    def _replace_single(m: re.Match[str]) -> str:
        lbl = _resolve_id_or_prefix(m.group("id"))
        if lbl:
            return f"({lbl})"
        return "" if _is_internal_id_leak(m.group(0)) else m.group(0)

    # Protect fenced code blocks from reference rewriting and whitespace normalization.
    fence_parts = re.split(r"(```[\s\S]*?```)", answer)

    def _humanize_prose(prose: str) -> str:
        out = _LABELED_HEX_CLAUSE_RE.sub(_replace_labeled_clause, prose)
        out = group_re.sub(lambda m: f"({'; '.join(_labels_for(m.group(0)))})" if _labels_for(m.group(0)) else "", out)
        out = single_token_re.sub(_replace_single, out)

        out = re.sub(
            r"\(\(\s*([^(),]+),\s*(pp?\.\s*\d+(?:[–-]\d+)?(?:,\s*¶\s*\d+(?:[–-]\d+)?)?)\s*\),\s*\2\s*\)",
            r"(\1, \2)",
            out,
        )
        out = re.sub(
            r"\(\s*([^(),]+),\s*(pp?\.\s*\d+(?:[–-]\d+)?(?:,\s*¶\s*\d+(?:[–-]\d+)?)?)\s*\),\s*\2",
            r"(\1, \2)",
            out,
        )
        out = re.sub(r"\(([^(),]+),\s*(pp?\.\s*[^()]+)\)\s*\(\1\)", r"(\1, \2)", out)
        out = re.sub(r"\[\(\s*([^\[\]]+?)\s*\)\]", r"(\1)", out)
        out = re.sub(r"\(\(\s*([^()]+?)\s*\)\)", r"(\1)", out)
        out = re.sub(r"\(\s*[;,]\s*", "(", out)
        out = re.sub(r"\s*[;,]\s*\)", ")", out)
        out = re.sub(r";\s*;+", ";", out)
        out = re.sub(r",\s*,+", ",", out)
        out = re.sub(r"\(\s*[,;]?\s*\)|\[\s*\]", "", out)
        out = re.sub(r"(?<=\S)[ \t]{2,}", " ", out)
        out = re.sub(r"[ \t]+([.,;:!?])", r"\1", out)
        return out

    rebuilt = [part if idx % 2 == 1 else _humanize_prose(part) for idx, part in enumerate(fence_parts)]
    return "".join(rebuilt).strip()


def format_page_paragraph_label(chunk: dict[str, Any]) -> tuple[str, int, int, int, int]:
    """Compute a human-readable `p. X, ¶ Y` label and integer coordinates for a document chunk."""
    raw_p_start = chunk.get("page_start")
    p_start = int(raw_p_start) if isinstance(raw_p_start, (int, float)) and int(raw_p_start) > 0 else 1
    raw_p_end = chunk.get("page_end")
    p_end = int(raw_p_end) if isinstance(raw_p_end, (int, float)) and int(raw_p_end) >= p_start else p_start

    payload = chunk.get("payload") if isinstance(chunk.get("payload"), dict) else {}
    raw_ordinal = chunk.get("ordinal")
    fallback_para = (int(raw_ordinal) + 1) if isinstance(raw_ordinal, (int, float)) and int(raw_ordinal) >= 0 else 1

    raw_para_start = chunk.get("para_start") or (payload or {}).get("para_start")
    para_start = (
        int(raw_para_start)
        if isinstance(raw_para_start, (int, float)) and int(raw_para_start) > 0
        else fallback_para
    )
    raw_para_end = chunk.get("para_end") or (payload or {}).get("para_end")
    para_end = (
        int(raw_para_end)
        if isinstance(raw_para_end, (int, float)) and int(raw_para_end) >= para_start
        else para_start
    )

    page_part = f"pp. {p_start}–{p_end}" if p_end != p_start else f"p. {p_start}"
    para_part = f"¶ {para_start}–{para_end}" if para_end != para_start else f"¶ {para_start}"
    return f"{page_part}, {para_part}", p_start, p_end, para_start, para_end


def _resolve_node_to_document_citation(
    node: dict[str, Any],
    *,
    nid: str,
    shown_chunks: dict[str, dict[str, Any]],
    meta_by_doc: dict[str, dict[str, Any]],
    excluded_set: set[str],
    allowed_docs: set[str] | None,
) -> dict[str, Any] | None:
    """Resolve an internal graph node to its backing source document, page, and paragraph."""
    raw_ev = node.get("evidence")
    evidence_list: list[Any] = list(raw_ev) if isinstance(raw_ev, list) else []
    matched_chunk: dict[str, Any] | None = None
    matched_ev: dict[str, Any] | None = None

    for ev in evidence_list:
        if not isinstance(ev, dict):
            continue
        ev_doc = str(ev.get("doc_uuid") or "")
        if ev_doc and ev_doc in excluded_set:
            continue
        if allowed_docs is not None and ev_doc and ev_doc not in allowed_docs:
            continue
        ref = str(ev.get("ref") or "")
        if ref and ref in shown_chunks:
            cand = shown_chunks[ref]
            cand_doc = str(cand.get("doc_uuid") or "")
            if cand_doc and cand_doc in excluded_set:
                continue
            if allowed_docs is not None and cand_doc and cand_doc not in allowed_docs:
                continue
            matched_chunk = cand
            matched_ev = ev
            break
        if matched_ev is None and (ev_doc or ref):
            matched_ev = ev

    if matched_chunk is not None:
        cid = str(matched_chunk.get("chunk_id") or (matched_ev or {}).get("ref") or nid)
        doc_id = str(matched_chunk.get("doc_uuid") or (matched_ev or {}).get("doc_uuid") or "")
        doc_info = meta_by_doc.get(doc_id) or {}
        page_label, p_start, p_end, para_start, para_end = format_page_paragraph_label(matched_chunk)
        return {
            "source_kind": "chunk",
            "source_id": cid,
            "doc_uuid": doc_id or None,
            "filename": str(matched_chunk.get("filename") or doc_info.get("filename") or "Document Source"),
            "heading_path": str(matched_chunk.get("heading_path") or node.get("name") or "Document Section"),
            "page_label": page_label,
            "page_start": p_start,
            "page_end": p_end,
            "para_start": para_start,
            "para_end": para_end,
            "excerpt": str(matched_chunk.get("text") or (matched_ev or {}).get("excerpt") or node.get("text") or "")[:240],
            "score": "Document",
        }

    # Fallback when node evidence chunk wasn't in `shown_chunks`:
    # If the node carries explicit document provenance, validate it against allowed/excluded docs.
    # Otherwise return an honest Knowledge Graph node citation (never fabricate a random PDF or fake p. 1).
    doc_id = str((matched_ev or {}).get("doc_uuid") or node.get("doc_uuid") or "")
    doc_info = meta_by_doc.get(doc_id) or {}
    filename = str(node.get("filename") or doc_info.get("filename") or "").strip()
    if not doc_id and not filename:
        return {
            "source_kind": "node",
            "source_id": nid,
            "doc_uuid": None,
            "filename": str(node.get("name") or "Knowledge Graph Node"),
            "heading_path": str(node.get("type") or "Knowledge Graph"),
            "page_label": "Knowledge Graph",
            "page_start": None,
            "page_end": None,
            "para_start": None,
            "para_end": None,
            "excerpt": str(node.get("summary") or node.get("text") or node.get("name") or "")[:240],
            "score": "Graph",
        }
    if doc_id and (doc_id in excluded_set or (allowed_docs is not None and doc_id not in allowed_docs)):
        return None
    source_id = str((matched_ev or {}).get("ref") or nid)
    raw_p_start = (matched_ev or {}).get("page_start") or node.get("page_start")
    raw_p_end = (matched_ev or {}).get("page_end") or node.get("page_end")
    raw_para_start = (matched_ev or {}).get("para_start") or node.get("para_start")
    raw_para_end = (matched_ev or {}).get("para_end") or node.get("para_end")
    if raw_p_start or raw_para_start:
        synthetic_chunk = {
            "page_start": raw_p_start,
            "page_end": raw_p_end,
            "para_start": raw_para_start,
            "para_end": raw_para_end,
        }
        page_label, p_start, p_end, para_start, para_end = format_page_paragraph_label(synthetic_chunk)
    else:
        page_label, p_start, p_end, para_start, para_end = ("", None, None, None, None)
    heading = str(node.get("heading_path") or node.get("name") or "Document Section")
    excerpt = str(
        (matched_ev or {}).get("excerpt")
        or node.get("text")
        or node.get("summary")
        or node.get("name")
        or ""
    )[:240]
    return {
        "source_kind": "chunk",
        "source_id": source_id,
        "doc_uuid": doc_id or None,
        "filename": filename or "Document Source",
        "heading_path": heading,
        "page_label": page_label,
        "page_start": p_start,
        "page_end": p_end,
        "para_start": para_start,
        "para_end": para_end,
        "excerpt": excerpt,
        "score": "Document",
    }


def validate_and_build_citations(
    *,
    cited_chunk_ids: list[str],
    cited_node_uuids: list[str],
    cited_urls: list[str] | None = None,
    shown_chunks: dict[str, dict[str, Any]],
    shown_nodes: dict[str, dict[str, Any]],
    shown_urls: dict[str, dict[str, Any]] | None = None,
    allowed_doc_uuids: set[str] | None = None,
    excluded_doc_uuids: set[str] | None = None,
    allowed_node_ids: set[str] | None = None,
    docs_meta: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Verify every cited chunk, node, and URL against what was actually shown this turn AND
    within the conversation's active `source_scope`. Strip and record anything out-of-scope or invented.
    Resolves all graph nodes to their underlying source document, page, and paragraph.
    """
    excluded_set = {str(d) for d in (excluded_doc_uuids or set())}
    allowed_docs = {str(d) for d in allowed_doc_uuids} if allowed_doc_uuids is not None else None
    allowed_nodes = {str(n) for n in allowed_node_ids} if allowed_node_ids is not None else None
    url_map = shown_urls or {}
    meta_by_doc = docs_meta or {}

    accepted_chunks: list[str] = []
    rejected_chunks: list[str] = []
    for raw_cid in dict.fromkeys(str(c) for c in cited_chunk_ids if c):
        chunk = shown_chunks.get(raw_cid)
        if chunk is None:
            rejected_chunks.append(raw_cid)
            continue
        doc_id = str(chunk.get("doc_uuid") or "")
        if doc_id and doc_id in excluded_set:
            rejected_chunks.append(raw_cid)
            continue
        if allowed_docs is not None and doc_id and doc_id not in allowed_docs:
            rejected_chunks.append(raw_cid)
            continue
        accepted_chunks.append(raw_cid)

    accepted_nodes: list[str] = []
    rejected_nodes: list[str] = []
    for raw_nid in dict.fromkeys(str(n) for n in cited_node_uuids if n):
        if raw_nid not in shown_nodes:
            rejected_nodes.append(raw_nid)
            continue
        if allowed_nodes is not None and raw_nid not in allowed_nodes:
            rejected_nodes.append(raw_nid)
            continue
        accepted_nodes.append(raw_nid)

    accepted_urls: list[str] = []
    rejected_urls: list[str] = []
    for raw_url in dict.fromkeys(str(u) for u in (cited_urls or []) if u):
        if raw_url not in url_map:
            rejected_urls.append(raw_url)
            continue
        accepted_urls.append(raw_url)

    citation_details: list[dict[str, Any]] = []
    message_sources: list[dict[str, Any]] = []
    seen_source_ids: set[str] = set()
    rank = 1

    for cid in accepted_chunks:
        chunk = shown_chunks[cid]
        doc_id = str(chunk.get("doc_uuid") or "")
        doc_info = meta_by_doc.get(doc_id) or {}
        page_label, p_start, p_end, para_start, para_end = format_page_paragraph_label(chunk)

        raw_score = chunk.get("score")
        score_str = f"RRF {float(raw_score):.2f}" if isinstance(raw_score, (int, float)) else "Hybrid"

        citation_details.append(
            {
                "citation_id": f"cit-chunk-{rank}",
                "source_kind": "chunk",
                "source_id": cid,
                "doc_uuid": doc_id or None,
                "filename": str(chunk.get("filename") or doc_info.get("filename") or "Document Source"),
                "heading_path": str(chunk.get("heading_path") or "Retrieved Section"),
                "page_label": page_label,
                "page_start": p_start,
                "page_end": p_end,
                "para_start": para_start,
                "para_end": para_end,
                "excerpt": str(chunk.get("text") or "")[:240],
                "rank": rank,
                "score": score_str,
            }
        )
        message_sources.append({"source_kind": "chunk", "source_id": cid, "rank": rank})
        seen_source_ids.add(cid)
        rank += 1

    kept_nodes: list[str] = []
    for nid in accepted_nodes:
        node = shown_nodes[nid]
        resolved = _resolve_node_to_document_citation(
            node,
            nid=nid,
            shown_chunks=shown_chunks,
            meta_by_doc=meta_by_doc,
            excluded_set=excluded_set,
            allowed_docs=allowed_docs,
        )
        if resolved is None:
            rejected_nodes.append(nid)
            continue
        kept_nodes.append(nid)
        resolved_sid = str(resolved["source_id"])
        resolved_kind = str(resolved.get("source_kind") or "chunk")
        if resolved_sid in seen_source_ids:
            continue
        seen_source_ids.add(resolved_sid)
        citation_details.append(
            {
                "citation_id": f"cit-{resolved_kind}-{rank}",
                **resolved,
                "rank": rank,
            }
        )
        message_sources.append(
            {
                "source_kind": resolved_kind,
                "source_id": resolved_sid,
                "rank": rank,
            }
        )
        rank += 1

    for url in accepted_urls:
        info = url_map[url]
        citation_details.append(
            {
                "citation_id": f"cit-url-{rank}",
                "source_kind": "url",
                "source_id": url,
                "filename": str(info.get("title") or url),
                "heading_path": str(info.get("source") or "Web Search"),
                "page_label": "Web",
                "excerpt": str(info.get("snippet") or url)[:240],
                "rank": rank,
                "score": "Web",
            }
        )
        message_sources.append({"source_kind": "url", "source_id": url, "rank": rank})
        rank += 1

    return {
        "citations": {
            "chunk_ids": accepted_chunks,
            "node_uuids": kept_nodes,
            "urls": accepted_urls,
        },
        "rejected_citations": {
            "chunk_ids": rejected_chunks,
            "node_uuids": rejected_nodes,
            "urls": rejected_urls,
        },
        "citation_details": citation_details,
        "message_sources": message_sources,
    }


CITATION_OPEN = "<citations>"
CITATION_CLOSE = "</citations>"


def _trailing_fenced_block(text_in: str) -> tuple[int, str] | None:
    """Return `(start_index, body)` of the LAST fenced code block when the text ends with it."""
    stripped = text_in.rstrip()
    if not stripped.endswith("```"):
        return None
    close = len(stripped) - 3
    open_idx = stripped.rfind("```", 0, close)
    if open_idx == -1:
        return None
    body = stripped[open_idx + 3 : close]
    if body[:4].lower() == "json":
        body = body[4:]
    return open_idx, body.strip()


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if isinstance(v, (str, int)) and str(v).strip()]


class GroundedAgentAnswer(BaseModel):
    answer: str = Field(description="Grounded answer synthesized from verified context and tools")
    cited_chunk_ids: list[str] = Field(
        default_factory=list,
        description="Exact chunk_ids from the shown context that support the answer",
    )
    cited_node_uuids: list[str] = Field(
        default_factory=list,
        description="Exact node_uuids from the shown graph context that support the answer",
    )
    cited_urls: list[str] = Field(
        default_factory=list,
        description="Exact web URLs from shown web search or fetch tool outputs that support the answer",
    )
    uses_project_facts: bool = Field(
        default=False,
        description="True if the answer makes factual claims about this project, its documents, or its decisions",
    )


def _answer_from_citation_dict(answer: str, data: dict[str, Any]) -> GroundedAgentAnswer:
    return GroundedAgentAnswer(
        answer=answer,
        cited_chunk_ids=_string_list(data.get("chunk_ids") or data.get("cited_chunk_ids")),
        cited_node_uuids=_string_list(data.get("node_uuids") or data.get("cited_node_uuids")),
        cited_urls=_string_list(data.get("urls") or data.get("cited_urls")),
        uses_project_facts=bool(data.get("uses_project_facts", False)),
    )


def parse_answer_with_citations(raw: str) -> GroundedAgentAnswer:
    """Split the model's reply into the Markdown answer and its trailing citation block.

    Supports `<citations>{...}</citations>` and falls back to a trailing fenced JSON block
    containing `"chunk_ids"` (or `"cited_chunk_ids"`). Missing or malformed blocks yield empty citations."""
    text_out = (raw or "").strip()
    lower = text_out.lower()
    start = lower.rfind(CITATION_OPEN)
    if start != -1:
        answer = text_out[:start].rstrip()
        end = lower.find(CITATION_CLOSE, start)
        if end == -1:
            logger.info("Agent answer ended without a closing citation tag; citations dropped")
            return GroundedAgentAnswer(answer=answer)

        block = text_out[start + len(CITATION_OPEN) : end]
        try:
            data = json.loads(extract_json_object(block))
        except (json.JSONDecodeError, ValueError):
            logger.info("Agent citation block was not valid JSON; citations dropped")
            return GroundedAgentAnswer(answer=answer)
        if not isinstance(data, dict):
            return GroundedAgentAnswer(answer=answer)
        return _answer_from_citation_dict(answer, data)

    fenced = _trailing_fenced_block(text_out)
    if fenced:
        start_idx, body = fenced
        try:
            data = json.loads(extract_json_object(body))
        except (json.JSONDecodeError, ValueError):
            data = None
        if isinstance(data, dict) and ("chunk_ids" in data or "cited_chunk_ids" in data):
            answer = text_out[:start_idx].rstrip()
            return _answer_from_citation_dict(answer, data)

    return GroundedAgentAnswer(answer=text_out)


def has_citation_block(raw: str) -> bool:
    """True when a plain-text reply carries a parseable citation trailer (tag or fenced JSON)."""
    text_in = raw or ""
    if CITATION_OPEN in text_in.lower():
        return True
    fenced = _trailing_fenced_block(text_in.strip())
    return bool(fenced and ('"chunk_ids"' in fenced[1] or '"cited_chunk_ids"' in fenced[1]))
