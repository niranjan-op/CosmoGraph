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


def test_short_quote_still_verified_against_source():
    assert verify_findings([finding("c1", "unrelated")], LEDGER) == []
    assert verify_findings([finding("c1", "")], LEDGER) == []
    assert len(verify_findings([finding("c1", "brown fox")], LEDGER)) == 1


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


def test_graph_node_ledger_includes_text_and_embedded_chunk_refs():
    node_text = "ProofPath evaluates engineering skills through a skill graph and adaptive assessments."
    excerpt = "ProofPath: An Adaptive Skill-Verification and Personalized Upskilling Platform"
    ctx = SimpleNamespace(
        shown_chunks={},
        shown_nodes={
            "node-1": {
                "node_uuid": "node-1",
                "name": "ProofPath Platform",
                "summary": "A career-readiness platform.",
                "text": node_text,
                "evidence": [
                    {
                        "kind": "chunk",
                        "ref": "chunk-ref-1",
                        "doc_uuid": "doc-1",
                        "excerpt": excerpt,
                    }
                ],
            }
        },
        shown_urls={},
        web_items=[],
        docs_meta={"doc-1": {"filename": "final.pdf"}},
    )
    items = ledger_from_tool_context(ctx)
    ledger = merge_ledger({}, items)

    assert "node-1" in ledger
    assert "chunk-ref-1" in ledger
    assert ledger["chunk-ref-1"].type == "chunk"
    assert ledger["chunk-ref-1"].doc_uuid == "doc-1"
    assert ledger["chunk-ref-1"].title == "final.pdf"

    verified = verify_findings(
        [
            finding("node-1", "evaluates engineering skills through a skill graph"),
            finding("node-1", "Adaptive Skill-Verification and Personalized Upskilling"),
            finding("chunk-ref-1", "Adaptive Skill-Verification and Personalized Upskilling"),
        ],
        ledger,
    )
    assert len(verified) == 3


def test_verify_findings_supports_ellipsis_quotes_and_rejects_fabricated_segments():
    long_text = (
        "IEEE 830 specifies software requirements including functional requirements, "
        "performance constraints, interface specifications, and full traceability matrices."
    )
    ledger = {"u1": EvidenceItem(id="u1", type="url", url="https://example.org/srs/", text=long_text)}

    good_ellipsis = finding("u1", "IEEE 830 specifies software requirements ... full traceability matrices")
    bad_order = finding("u1", "full traceability matrices ... IEEE 830 specifies software requirements")
    bad_segment = finding("u1", "IEEE 830 specifies software requirements ... completely invented clause")
    verified = verify_findings([good_ellipsis, bad_order, bad_segment], ledger)
    assert len(verified) == 1
    assert verified[0].evidence[0].quote == good_ellipsis.evidence[0].quote


def test_verify_findings_normalizes_trailing_slash_urls():
    ledger = {
        "https://example.org/ieee-830/": EvidenceItem(
            id="https://example.org/ieee-830/",
            type="url",
            url="https://example.org/ieee-830/",
            text="IEEE 830 defines mandatory sections for an SRS.",
        )
    }
    verified = verify_findings(
        [finding("https://example.org/ieee-830", "IEEE 830 defines mandatory sections for an SRS.")],
        ledger,
    )
    assert len(verified) == 1
    assert verified[0].evidence[0].id == "https://example.org/ieee-830/"


def test_verify_findings_keeps_valid_refs_when_one_ref_is_bad():
    ledger = {
        "c1": EvidenceItem(
            id="c1",
            type="chunk",
            text="ProofPath uses Next.js 16 and MongoDB Atlas with a two-tier pipeline—daily offline refresh.",
        )
    }
    multi_ref = Finding(
        claim="ProofPath uses Next.js 16 and a two-tier pipeline.",
        requirement="R9",
        evidence=[
            EvidenceRef(id="chunk_id: c1", quote="Next js 16 and MongoDB Atlas with a two tier pipeline - daily offline refresh"),
            EvidenceRef(id="(final.pdf, p. 12)", quote="nonexistent ref label"),
        ],
        confidence="high",
    )
    verified = verify_findings([multi_ref], ledger)
    assert len(verified) == 1
    assert verified[0].verified is True
    assert [ref.id for ref in verified[0].evidence] == ["c1"]
