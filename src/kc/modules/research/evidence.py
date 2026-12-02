"""Evidence ledger: what the agents actually saw, and verification of findings against it."""
import re

from src.kc.modules.chat.tools import TurnToolContext
from src.kc.modules.research.schema import EvidenceItem, Finding

_MIN_QUOTE_LEN = 12


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]|_", "", text.lower()).split())


def ledger_from_tool_context(ctx: TurnToolContext) -> list[EvidenceItem]:
    items: list[EvidenceItem] = []
    for cid, c in ctx.shown_chunks.items():
        if c.get("text"):
            items.append(EvidenceItem(
                id=str(cid), type="chunk", doc_uuid=str(c["doc_uuid"]) if c.get("doc_uuid") else None,
                page=c.get("page_start"), title=c.get("filename") or c.get("heading"), text=c["text"]))
    for nid, n in ctx.shown_nodes.items():
        text = n.get("summary") or n.get("description")
        if text:
            items.append(EvidenceItem(id=str(nid), type="node", title=n.get("name"), text=text))
    for url, u in ctx.shown_urls.items():
        # shown_urls keeps only a short snippet of fetched pages; the full text is in web_items.
        full = max((w.get("content") or w.get("snippet") or "" for w in ctx.web_items if w.get("url") == url), key=len, default="")
        text = full or u.get("text") or u.get("snippet")
        if text:
            items.append(EvidenceItem(id=url, type="url", url=url, title=u.get("title"), text=text))
    return items


def merge_ledger(existing: dict[str, EvidenceItem], new: list[EvidenceItem]) -> dict[str, EvidenceItem]:
    merged = dict(existing)
    for item in new:
        merged.setdefault(item.id, item)
    return merged


def verify_findings(findings: list[Finding], ledger: dict[str, EvidenceItem]) -> list[Finding]:
    verified = []
    for f in findings:
        ok = True
        for ref in f.evidence:
            item = ledger.get(ref.id)
            q = _norm(ref.quote)
            if item is None or (len(q) >= _MIN_QUOTE_LEN and q not in _norm(item.text)):
                ok = False
                break
        if ok:
            verified.append(f.model_copy(update={"verified": True}))
    return verified
