from types import SimpleNamespace

from src.kc.modules.research.evidence import (
    ledger_from_tool_context,
    merge_ledger,
    verify_findings,
)
from src.kc.modules.research.schema import EvidenceItem, EvidenceRef, Finding

TEXT = "The quick brown fox, jumps over the lazy dog."
LEDGER = {"c1": EvidenceItem(id="c1", type="chunk", text=TEXT)}


def finding(eid, quote):
    return Finding(claim="x", requirement="R1", evidence=[EvidenceRef(id=eid, quote=quote)], confidence="high")


def test_quote_must_match_source_text():
    out = verify_findings([finding("c1", "QUICK brown   fox jumps"), finding("c1", "a slow green turtle")], LEDGER)
    assert len(out) == 1 and out[0].verified and out[0].evidence[0].quote.startswith("QUICK")


def test_unknown_evidence_id_dropped():
    assert verify_findings([finding("nope", "quick brown fox")], LEDGER) == []


def test_short_quote_only_needs_id():
    assert len(verify_findings([finding("c1", "unrelated")], LEDGER)) == 1


def test_ledger_dedupes_by_id():
    a = EvidenceItem(id="c1", type="chunk", text="first")
    b = EvidenceItem(id="c1", type="chunk", text="second")
    merged = merge_ledger({"c1": a}, [b, EvidenceItem(id="u", type="url", text="t")])
    assert merged["c1"].text == "first" and set(merged) == {"c1", "u"}


def test_ledger_from_tool_context():
    ctx = SimpleNamespace(
        shown_chunks={
            "c1": {"chunk_id": "c1", "doc_uuid": "d", "text": "hi", "page_start": 3, "filename": "f.pdf"},
            "c2": {"chunk_id": "c2", "text": ""},
        },
        shown_nodes={"n1": {"node_uuid": "n1", "summary": "sum", "name": "Node"}},
        shown_urls={"http://a": {"title": "T", "snippet": "snip"}},
        web_items=[],
    )
    got = {i.id: i for i in ledger_from_tool_context(ctx)}
    assert set(got) == {"c1", "n1", "http://a"}
    assert got["c1"].page == 3 and got["c1"].title == "f.pdf"
    assert got["n1"].title == "Node" and got["http://a"].text == "snip"


def test_fetched_url_uses_full_content_from_web_items():
    tail = "deep detail found only far past the snippet"
    ctx = SimpleNamespace(
        shown_chunks={}, shown_nodes={},
        shown_urls={"http://a": {"title": "T", "snippet": "short"}},
        web_items=[{"url": "http://a", "title": "T", "content": "short " + "x " * 200 + tail}],
    )
    ledger = merge_ledger({}, ledger_from_tool_context(ctx))
    assert len(verify_findings([finding("http://a", tail)], ledger)) == 1


def test_longest_web_item_content_wins_not_lexicographic():
    tail = "quoted tail beyond the snippet"
    ctx = SimpleNamespace(
        shown_chunks={}, shown_nodes={},
        shown_urls={"http://a": {"title": "T", "snippet": "zzz"}},
        web_items=[{"url": "http://a", "content": "zzz"}, {"url": "http://a", "content": "aaa " + tail}],
    )
    ledger = merge_ledger({}, ledger_from_tool_context(ctx))
    assert len(verify_findings([finding("http://a", tail)], ledger)) == 1
