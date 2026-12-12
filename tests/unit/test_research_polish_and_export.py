"""Unit tests for document polish stage, deterministic de-slop pass, and clean vs audit exports."""
from __future__ import annotations

import io
import uuid
from typing import Any

import httpx
import pypdfium2 as pdfium
import pytest
from docx import Document
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

import main
from src.kc.modules.exports import (
    build_research_report_export,
    build_research_report_markdown,
    export_filename,
    render_docx,
    render_pdf,
    render_txt,
)
from src.kc.modules.research import events as events_mod
from src.kc.modules.research import graph as graph_mod
from src.kc.modules.research.deslop import (
    clean_document_title,
    deslop_markdown,
    infer_document_genre,
    strip_internal_report_sections,
)
from src.kc.modules.research.graph import (
    AnalyseOutput,
    PlanOutput,
    PlanQAOutput,
    PolishedDocumentOutput,
    ReportDraftOutput,
    ReportSection,
    ReportSentence,
    ReportVerificationOutput,
    RequirementsOutput,
    build_research_graph,
)
from src.kc.modules.research.schema import (
    CriterionResult,
    EvidenceItem,
    EvidenceRef,
    Finding,
    FindingsV1,
    Requirement,
    ResearchTask,
    TaskBudget,
)
from src.kc.modules.research.state import ResearchContext
from src.kc.modules.research.subagent import SubagentOutcome
from tests.unit.fakes import ScriptedChatModel


def test_deslop_strips_ai_tells_and_preserves_code_urls_and_tables() -> None:
    raw = """\
Sure, here is the comprehensive SRS document for your project.

## R1: System Overview

According to the provided documents, the platform leverages cutting-edge PostgreSQL to delve into data seamlessly (proposal.pdf, p. 3).
It is worth noting that the CLI runs `utilize --leverage` against https://example.com/delve-api.

| Module | Purpose |
| :--- | :--- |
| Auth | Utilizes JWT tokens |

```python
# Do not touch code comments: leverage cutting-edge delve
def utilize():
    return "seamlessly"
```

## Evidence Gaps

- Missing SLA target.

## Conflicts

- Budget mismatch.

## Sources

- proposal.pdf (p. 3)

I hope this helps! Let me know if you would like me to revise anything.
"""
    cleaned = deslop_markdown(strip_internal_report_sections(raw))

    assert "Sure, here is" not in cleaned
    assert "I hope this helps" not in cleaned
    assert "According to the provided documents" not in cleaned
    assert "(proposal.pdf, p. 3)" not in cleaned
    assert "It is worth noting" not in cleaned
    assert "## R1:" not in cleaned
    assert "## System Overview" in cleaned
    assert "## Evidence Gaps" not in cleaned
    assert "## Conflicts" not in cleaned
    assert "## Sources" not in cleaned
    assert "uses modern PostgreSQL to examine data cleanly." in cleaned
    assert "| Auth | Uses JWT tokens |" in cleaned
    # Inline code, URLs, and fenced code blocks must remain untouched.
    assert "`utilize --leverage`" in cleaned
    assert "https://example.com/delve-api" in cleaned
    assert 'def utilize():\n    return "seamlessly"' in cleaned


def test_infer_document_genre_and_clean_title() -> None:
    assert infer_document_genre("Create an SRS following IEEE 830") == "Software Requirements Specification (SRS)"
    assert infer_document_genre("Draft a project proposal for funding") == "Project Proposal"
    assert infer_document_genre("Write an executive brief for leadership") == "Executive Brief"
    assert clean_document_title("Create an SRS for Atlas Platform?") == "SRS for Atlas Platform"
    assert clean_document_title("Deep Research Report: Payments Architecture") == "Payments Architecture"


@pytest.mark.asyncio
async def test_polish_node_generates_submission_ready_deliverable_while_keeping_audit_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_subagent(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        return SubagentOutcome(
            task_id=task.task_id,
            result=FindingsV1(
                task_id=task.task_id,
                status="complete",
                findings=[
                    Finding(
                        claim="The API uses OAuth 2.0 bearer tokens with 15-minute expiry.",
                        requirement="R1",
                        evidence=[EvidenceRef(id="c1", quote="OAuth 2.0 bearer tokens expire in 15 minutes.")],
                        confidence="high",
                        verified=True,
                    )
                ],
                criteria=[CriterionResult(criterion="Complete T1", met=True)],
            ),
            evidence=[
                EvidenceItem(
                    id="c1",
                    type="chunk",
                    doc_uuid="doc-1",
                    page=4,
                    title="SecuritySpec.pdf",
                    text="OAuth 2.0 bearer tokens expire in 15 minutes.",
                )
            ],
            llm_calls=1,
            escalated=False,
        )

    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(
            responses=[RequirementsOutput(requirements=[Requirement(id="R1", text="Authentication", source="question")])]
        ),
        "plan": ScriptedChatModel(
            responses=[
                PlanOutput(
                    tasks=[
                        ResearchTask(
                            task_id="T1",
                            objective="Check auth",
                            owns=["R1"],
                            specialty="Security engineer",
                            tools=["search"],
                            budget=TaskBudget(max_tool_calls=3, max_output_tokens=1500),
                            acceptance_criteria=["Complete T1"],
                        )
                    ]
                )
            ]
        ),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "report": ScriptedChatModel(
            responses=[
                ReportDraftOutput(
                    title="Create an SRS for Atlas",
                    executive_summary="Atlas authenticates requests with OAuth 2.0.",
                    sections=[
                        ReportSection(
                            requirement_id="R1",
                            heading="R1: Authentication",
                            sentences=[
                                ReportSentence(
                                    text="According to the provided documents, the API utilizes OAuth 2.0 bearer tokens with 15-minute expiry.",
                                    evidence_ids=["c1"],
                                )
                            ],
                        )
                    ],
                    evidence_gaps=["Rate limit numbers not specified."],
                    conflicts=[],
                )
            ]
        ),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
        "polish": ScriptedChatModel(
            responses=[
                PolishedDocumentOutput(
                    title="Atlas Software Requirements Specification",
                    subtitle="Version 1.0 Technical Specification",
                    document_type="Software Requirements Specification (SRS)",
                    markdown=(
                        "## 1. Introduction\n\n"
                        "Atlas authenticates API traffic using OAuth 2.0 bearer tokens.\n\n"
                        "## 2. Security Requirements\n\n"
                        "| ID | Requirement | Specification |\n"
                        "| :--- | :--- | :--- |\n"
                        "| SEC-01 | Token Expiry | Access tokens expire after 15 minutes. |\n"
                    ),
                )
            ]
        ),
    }

    emitted: list[str] = []

    async def fake_emit(run_uuid: str, kind: str, payload: dict[str, Any]) -> None:
        emitted.append(kind)

    monkeypatch.setattr(events_mod, "emit", fake_emit)
    monkeypatch.setattr(graph_mod, "model_for_step", lambda step, **kw: models[step])
    monkeypatch.setattr(graph_mod, "run_subagent", fake_subagent)

    ctx = ResearchContext(
        run_uuid=str(uuid.uuid4()),
        project_uuid="proj-1",
        user_uuid="user-1",
        convo_uuid="convo-1",
        mode="managed",
        model_set="nvidia",
        tier_map={"light": "L", "medium": "M", "reasoning": "R"},
        byok_model=None,
        byok_api_key=None,
        base_url=None,
        serp_api_key=None,
        web_enabled=False,
        source_scope=["doc-1"],
        excluded_docs=[],
        docs_meta={"doc-1": {"filename": "SecuritySpec.pdf", "doc_kind": "pdf", "page_count": 10}},
    )
    graph: Any = build_research_graph(InMemorySaver())
    cfg: dict[str, Any] = {"configurable": {"thread_id": "polish-1"}}
    await graph.ainvoke({"question": "Create an SRS for Atlas"}, config=cfg, context=ctx)
    final = await graph.ainvoke(Command(resume={"action": "approve"}), config=cfg, context=ctx)

    report = final["report"]
    assert "report_polished" in emitted
    assert report["title"] == "Atlas Software Requirements Specification"
    assert report["document_type"] == "Software Requirements Specification (SRS)"
    assert "| SEC-01 | Token Expiry |" in report["deliverable_markdown"]
    assert "Evidence Gaps" not in report["deliverable_markdown"]
    # Audit copy and structured provenance remain intact for the UI.
    assert "Evidence Gaps" in report["markdown"]
    assert len(report["citations"]) == 1


def _sample_completed_run() -> dict[str, Any]:
    return {
        "run_uuid": str(uuid.uuid4()),
        "project_uuid": str(uuid.uuid4()),
        "user_uuid": str(uuid.uuid4()),
        "question": "Create an SRS for Atlas",
        "status": "completed",
        "mode": "managed",
        "model_set": "nvidia",
        "report": {
            "title": "Atlas Software Requirements Specification",
            "subtitle": "System Specification",
            "document_type": "Software Requirements Specification (SRS)",
            "markdown": (
                "# Atlas Software Requirements Specification\n\n"
                "## R1: Auth\n\nAccording to the provided documents, Atlas uses OAuth 2.0.\n\n"
                "## Evidence Gaps\n\n- Missing SSO details.\n\n"
                "## Sources\n\n- SecuritySpec.pdf (p. 4)\n"
            ),
            "deliverable_markdown": (
                "# Atlas Software Requirements Specification\n\n"
                "## 1. Authentication\n\nAtlas authenticates API clients with OAuth 2.0 bearer tokens.\n"
            ),
            "citations": [
                {"id": "c1", "type": "chunk", "title": "SecuritySpec.pdf", "page": 4, "text": "OAuth 2.0"},
                {"id": "user_context", "type": "user", "title": "User prompt & clarifications", "text": "Prompt"},
                {"id": "u1", "type": "url", "title": "RFC 6749", "url": "https://datatracker.ietf.org/doc/html/rfc6749", "text": "OAuth"},
            ],
        },
    }


def test_clean_vs_audit_export_removes_ai_and_tool_fingerprints() -> None:
    run = _sample_completed_run()

    clean_doc = build_research_report_export(
        run,
        variant="clean",
        include_references=False,
        author="Jane Doe",
        organization="Acme Engineering",
        version="1.0",
    )
    assert clean_doc.branded is False
    assert clean_doc.sources == []
    assert export_filename(clean_doc.title, "pdf", branded=False) == "atlas-software-requirements-specification.pdf"

    # PDF has no CosmoGraph footer, no Deep Research Report/Suite header, and includes author metadata.
    pdf_bytes = render_pdf(clean_doc)
    pdf_doc = pdfium.PdfDocument(pdf_bytes)
    try:
        pdf_text = "\n".join(pdf_doc[i].get_textpage().get_text_bounded() for i in range(len(pdf_doc)))
    finally:
        pdf_doc.close()
    assert "CosmoGraph" not in pdf_text
    assert "Deep Research Report" not in pdf_text
    assert "Suite:" not in pdf_text
    assert "Evidence Gaps" not in pdf_text
    assert "Jane Doe" in pdf_text
    assert "Acme Engineering" in pdf_text
    assert "Page 1 of 1" in pdf_text

    # DOCX clears python-docx boilerplate comment, sets author, and omits Sources.
    docx_bytes = render_docx(clean_doc)
    word = Document(io.BytesIO(docx_bytes))
    assert word.core_properties.author == "Jane Doe"
    assert word.core_properties.comments == ""
    word_text = "\n".join(p.text for p in word.paragraphs)
    assert "CosmoGraph" not in word_text
    assert "Deep Research Report" not in word_text
    assert "Evidence Gaps" not in word_text
    assert "Author: Jane Doe" in word_text

    # Clean mode with include_references=True lists formal References without user_context / Passage.
    clean_with_refs = build_research_report_export(run, variant="clean", include_references=True)
    assert clean_with_refs.sources_heading == "References"
    assert [s.label for s in clean_with_refs.sources] == ["SecuritySpec.pdf", "RFC 6749"]
    assert all("Passage" not in s.detail and "User prompt" not in s.detail for s in clean_with_refs.sources)

    txt_out = render_txt(clean_with_refs).decode("utf-8")
    assert "References" in txt_out
    assert "CosmoGraph" not in txt_out

    # Clean markdown download adds clean header + optional References, no Evidence Gaps.
    _, md_clean = build_research_report_markdown(
        run,
        variant="clean",
        include_references=True,
        author="Jane Doe",
    )
    assert "**Author:** Jane Doe" in md_clean
    assert "## References" in md_clean
    assert "Evidence Gaps" not in md_clean
    assert "User prompt" not in md_clean

    # Audit mode retains full provenance and avoids duplicating Sources.
    audit_doc = build_research_report_export(run, variant="audit")
    assert audit_doc.branded is True
    assert len(audit_doc.sources) == 3
    audit_docx = Document(io.BytesIO(render_docx(audit_doc)))
    sources_headings = [p.text for p in audit_docx.paragraphs if p.text.strip() == "Sources"]
    assert len(sources_headings) == 1


@pytest.mark.asyncio
async def test_export_route_passes_clean_variant_and_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    run = _sample_completed_run()
    proj_id = run["project_uuid"]
    run_id = run["run_uuid"]
    user_id = run["user_uuid"]

    async def fake_member(*_a: Any, **_kw: Any) -> str:
        return "owner"

    async def fake_get_run(*_a: Any, **_kw: Any) -> dict[str, Any]:
        return run

    class _DummySession:
        async def commit(self) -> None:
            pass

        async def rollback(self) -> None:
            pass

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "get_research_run", fake_get_run)
    main.app.dependency_overrides[main.get_current_user] = lambda: {"user_uuid": user_id, "email": "a@b.com"}
    main.app.dependency_overrides[main.get_session] = lambda: _DummySession()

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as ac:
            resp = await ac.get(
                f"/projects/{proj_id}/research/runs/{run_id}/export",
                params={
                    "format": "md",
                    "variant": "clean",
                    "include_references": "true",
                    "author": "Jane Doe",
                    "version": "2.0",
                },
            )
            assert resp.status_code == 200
            assert 'filename="atlas-software-requirements-specification.md"' in resp.headers["content-disposition"]
            assert "**Author:** Jane Doe" in resp.text
            assert "**Version:** 2.0" in resp.text
            assert "## References" in resp.text
            assert "Evidence Gaps" not in resp.text

            resp_audit = await ac.get(
                f"/projects/{proj_id}/research/runs/{run_id}/export",
                params={"format": "md", "variant": "audit"},
            )
            assert resp_audit.status_code == 200
            assert 'filename="kc-atlas-software-requirements-specification.md"' in resp_audit.headers["content-disposition"]
            assert "Evidence Gaps" in resp_audit.text
    finally:
        main.app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_plan_qa_length_error_caps_tokens_and_proceeds_to_approval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_kwargs: dict[str, dict[str, Any]] = {}

    class _FailingQAModel(ScriptedChatModel):
        async def ainvoke(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("Could not parse response content as the length limit was reached")

    models: dict[str, Any] = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=[])]),
        "requirements": ScriptedChatModel(
            responses=[RequirementsOutput(requirements=[Requirement(id="R1", text="Scope", source="question")])]
        ),
        "plan": ScriptedChatModel(
            responses=[
                PlanOutput(
                    tasks=[
                        ResearchTask(
                            task_id="T1",
                            objective="Check scope",
                            owns=["R1"],
                            specialty="Analyst",
                            tools=["search"],
                            budget=TaskBudget(max_tool_calls=3, max_output_tokens=1500),
                            acceptance_criteria=["Complete T1"],
                        )
                    ]
                )
            ]
        ),
        "plan_qa": _FailingQAModel(responses=[]),
    }

    async def fake_emit(run_uuid: str, kind: str, payload: dict[str, Any]) -> None:
        pass

    def fake_model_for_step(step: str, **kwargs: Any) -> Any:
        seen_kwargs[step] = kwargs
        return models[step]

    monkeypatch.setattr(events_mod, "emit", fake_emit)
    monkeypatch.setattr(graph_mod, "model_for_step", fake_model_for_step)

    ctx = ResearchContext(
        run_uuid=str(uuid.uuid4()),
        project_uuid="proj-1",
        user_uuid="user-1",
        convo_uuid="convo-1",
        mode="managed",
        model_set="nvidia",
        tier_map={"light": "L", "medium": "M", "reasoning": "R"},
        byok_model=None,
        byok_api_key=None,
        base_url=None,
        serp_api_key=None,
        web_enabled=False,
        source_scope=["doc-1"],
        excluded_docs=[],
        docs_meta={"doc-1": {"filename": "Spec.pdf", "doc_kind": "pdf", "page_count": 5}},
    )
    graph: Any = build_research_graph(InMemorySaver())
    paused = await graph.ainvoke(
        {"question": "Write spec"},
        config={"configurable": {"thread_id": "qa-len-1"}},
        context=ctx,
    )
    assert paused["__interrupt__"][0].value["type"] == "approve_plan"
    assert seen_kwargs["plan_qa"].get("reasoning") is False
    assert seen_kwargs["plan_qa"].get("max_output_tokens") == 2048

