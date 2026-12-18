"""Evidence ledger: what the agents actually saw, and verification of findings against it."""
from __future__ import annotations

import re
from typing import Any

from src.kc.modules.chat.tools import TurnToolContext
from src.kc.modules.research.schema import EvidenceItem, EvidenceRef, Finding

_MIN_QUOTE_LEN = 12
_ELLIPSIS_RE = re.compile(r"\s*(?:\[\s*\.{2,}\s*\]|\.{3,}|…)\s*")
_REF_PREFIX_RE = re.compile(r"^(?:chunk_id|chunk|node_uuid|node|url|id)\s*[:=]\s*", re.IGNORECASE)


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]|_", " ", text.lower()).split())


def _node_combined_text(node: dict[str, Any]) -> str:
    """Combine all text fields shown to the model for a graph node (summary, description, text, excerpts)."""
    parts: list[str] = []
    for key in ("summary", "description", "text"):
        val = node.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val.strip())
    raw_ev = node.get("evidence")
    if isinstance(raw_ev, list):
        for ev in raw_ev:
            if isinstance(ev, dict):
                excerpt = ev.get("excerpt")
                if isinstance(excerpt, str) and excerpt.strip():
                    parts.append(excerpt.strip())
    return "\n".join(dict.fromkeys(parts))


def _lookup_ledger_item(
    ref_id: str,
    ledger: dict[str, EvidenceItem],
) -> tuple[str, EvidenceItem] | None:
    if ref_id in ledger:
        return ref_id, ledger[ref_id]
    clean = ref_id.strip()
    if clean in ledger:
        return clean, ledger[clean]
    unwrapped = clean.strip("[]()\"'` ")
    unwrapped = _REF_PREFIX_RE.sub("", unwrapped).strip().strip("[]()\"'` ")
    if unwrapped in ledger:
        return unwrapped, ledger[unwrapped]
    for candidate_base in (clean, unwrapped):
        if candidate_base.startswith(("http://", "https://")):
            base = candidate_base.rstrip("/")
            for candidate in (base, base + "/"):
                if candidate in ledger:
                    return candidate, ledger[candidate]
    return None


def _quote_matches(quote: str, source_text: str) -> bool:
    segments = [_norm(seg) for seg in _ELLIPSIS_RE.split(quote or "")]
    non_empty = [seg for seg in segments if seg]
    if not non_empty:
        return False
    norm_source = _norm(source_text)
    if not norm_source:
        return False
    cursor = 0
    for seg in non_empty:
        pos = norm_source.find(seg, cursor)
        if pos == -1:
            # Resilient fallback for minor PDF/OCR spacing diffs: require ordered token match when >= 4 tokens
            seg_tokens = seg.split()
            if len(seg_tokens) < 4:
                return False
            src_tokens = norm_source[cursor:].split()
            it = iter(src_tokens)
            if not all(tok in it for tok in seg_tokens):
                return False
            continue
        cursor = pos + len(seg)
    return True


def ledger_from_tool_context(ctx: TurnToolContext) -> list[EvidenceItem]:
    items: list[EvidenceItem] = []
    seen_ids: set[str] = set()
    docs_meta: dict[str, dict[str, Any]] = getattr(ctx, "docs_meta", None) or {}

    for cid, c in ctx.shown_chunks.items():
        if c.get("text"):
            sid = str(cid)
            seen_ids.add(sid)
            items.append(
                EvidenceItem(
                    id=sid,
                    type="chunk",
                    doc_uuid=str(c["doc_uuid"]) if c.get("doc_uuid") else None,
                    page=c.get("page_start"),
                    title=c.get("filename") or c.get("heading"),
                    text=c["text"],
                )
            )

    for nid, n in ctx.shown_nodes.items():
        node_text = _node_combined_text(n)
        if node_text:
            sid = str(nid)
            if sid not in seen_ids:
                seen_ids.add(sid)
                items.append(EvidenceItem(id=sid, type="node", title=n.get("name"), text=node_text))
        raw_ev = n.get("evidence")
        if isinstance(raw_ev, list):
            for ev in raw_ev:
                if not isinstance(ev, dict):
                    continue
                if ev.get("kind") != "chunk":
                    continue
                ref = str(ev.get("ref") or "").strip()
                excerpt = str(ev.get("excerpt") or "").strip()
                if not ref or not excerpt or ref in seen_ids:
                    continue
                doc_uuid = str(ev["doc_uuid"]) if ev.get("doc_uuid") else None
                doc_title = (docs_meta.get(doc_uuid) or {}).get("filename") if doc_uuid else None
                seen_ids.add(ref)
                items.append(
                    EvidenceItem(
                        id=ref,
                        type="chunk",
                        doc_uuid=doc_uuid,
                        title=doc_title or n.get("name"),
                        text=excerpt,
                    )
                )

    for url, u in ctx.shown_urls.items():
        # shown_urls keeps only a short snippet of fetched pages; the full text is in web_items.
        full = max((w.get("content") or w.get("snippet") or "" for w in ctx.web_items if w.get("url") == url), key=len, default="")
        text = full or u.get("text") or u.get("snippet")
        if text and url not in seen_ids:
            seen_ids.add(url)
            items.append(EvidenceItem(id=url, type="url", url=url, title=u.get("title"), text=text))
    return items


def merge_ledger(existing: dict[str, EvidenceItem], new: list[EvidenceItem]) -> dict[str, EvidenceItem]:
    merged = dict(existing)
    for item in new:
        prev = merged.get(item.id)
        if prev is None or (item.type == "url" and prev.type == "url" and len(item.text) > len(prev.text)):
            merged[item.id] = item
    return merged


def verify_findings_detailed(
    findings: list[Finding],
    ledger: dict[str, EvidenceItem],
) -> tuple[list[Finding], dict[str, int], list[str]]:
    """Verify findings against `ledger`, keeping each finding that has >=1 verified EvidenceRef.

    Returns `(verified_findings, drop_reason_counts, sample_diagnostics)`.
    """
    verified: list[Finding] = []
    drop_reasons: dict[str, int] = {}
    samples: list[str] = []

    for f in findings:
        valid_refs: list[EvidenceRef] = []
        finding_reasons: list[str] = []
        for ref in f.evidence:
            hit = _lookup_ledger_item(ref.id, ledger)
            if hit is None:
                finding_reasons.append("unknown_id")
                if len(samples) < 5:
                    samples.append(f"unknown_id {ref.id!r}")
                continue
            canonical_id, item = hit
            if not _quote_matches(ref.quote, item.text):
                finding_reasons.append("quote_mismatch")
                if len(samples) < 5:
                    samples.append(f"quote_mismatch on {canonical_id!r}")
                continue
            valid_refs.append(
                ref.model_copy(update={"id": canonical_id}) if canonical_id != ref.id else ref
            )

        if valid_refs:
            verified.append(f.model_copy(update={"verified": True, "evidence": valid_refs}))
        else:
            primary = finding_reasons[0] if finding_reasons else "no_valid_evidence"
            drop_reasons[primary] = drop_reasons.get(primary, 0) + 1

    return verified, drop_reasons, samples


def verify_findings(findings: list[Finding], ledger: dict[str, EvidenceItem]) -> list[Finding]:
    return verify_findings_detailed(findings, ledger)[0]
