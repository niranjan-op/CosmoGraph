"""Unit tests for v2 deep-research FastAPI routes, SSE events, error mapping, and monthly usage (Plan 2 Task 10)."""
from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

import main
from src.kc.core.auth import get_current_user
from src.kc.core.config import settings
from src.kc.core.db import get_session
from src.kc.modules.research import service as research_svc
from src.kc.modules.research.service import (
    InvalidInterruptPayloadError,
    ResearchConflictError,
    ResearchQuotaError,
)


class _DummySession:
    def __init__(self) -> None:
        self.events_log: list[str] = []

    async def commit(self) -> None:
        self.events_log.append("commit")

    async def rollback(self) -> None:
        self.events_log.append("rollback")

    async def close(self) -> None:
        self.events_log.append("close")


def _override_auth_and_session(user_id: str, session: _DummySession) -> None:
    async def _user() -> dict[str, str]:
        return {"user_uuid": user_id, "email": "dev@example.com"}

    async def _sess():
        yield session

    main.app.dependency_overrides[get_current_user] = _user
    main.app.dependency_overrides[get_session] = _sess


@pytest.mark.asyncio
async def test_create_route_validates_model_set(monkeypatch: pytest.MonkeyPatch) -> None:
    proj_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    sess = _DummySession()

    async def fake_member(*_a: Any, **_kw: Any) -> str:
        return "owner"

    async def fake_create_run(session: Any, **kwargs: Any) -> dict[str, Any]:
        sess.events_log.append(f"create_run:dispatch={kwargs.get('dispatch')}")
        return {
            "run_uuid": run_id,
            "project_uuid": proj_id,
            "user_uuid": user_id,
            "question": kwargs["question"],
            "model_set": kwargs["model_set"],
            "mode": kwargs["mode"],
            "status": "drafting",
        }

    def fake_launch(rid: str, *, resume: Any, keys: dict[str, str | None]) -> None:
        sess.events_log.append(f"launch:{rid}:{bool(keys.get('byok_api_key'))}")

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "create_run", fake_create_run)
    monkeypatch.setattr(research_svc.detached_research_runner, "launch", fake_launch)
    _override_auth_and_session(user_id, sess)

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as ac:
            # Missing model_set -> 422
            r_missing = await ac.post(
                f"/projects/{proj_id}/research/runs",
                json={"question": "Compare architectures"},
            )
            assert r_missing.status_code == 422

            # Invalid model_set -> 422
            r_bad = await ac.post(
                f"/projects/{proj_id}/research/runs",
                json={"question": "Compare architectures", "model_set": "openai"},
            )
            assert r_bad.status_code == 422

            # Valid BYOK create -> 201 and commit happens BEFORE detached runner launches.
            r_ok = await ac.post(
                f"/projects/{proj_id}/research/runs",
                headers={"X-LLM-Api-Key": "sk-or-secret-byok"},
                json={"question": "Compare architectures", "model_set": "nvidia", "mode": "byok"},
            )
            assert r_ok.status_code == 201
            assert r_ok.json()["run_uuid"] == run_id
            assert sess.events_log == [
                "create_run:dispatch=False",
                "commit",
                f"launch:{run_id}:True",
            ]
    finally:
        main.app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_respond_route_maps_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    proj_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    sess = _DummySession()
    behavior: dict[str, Any] = {"mode": "quota"}

    async def fake_member(*_a: Any, **_kw: Any) -> str:
        return "owner"

    async def fake_respond(session: Any, **kwargs: Any) -> dict[str, Any]:
        mode = behavior["mode"]
        if mode == "quota":
            raise ResearchQuotaError("Monthly limit reached", resets_at="2027-01-01T00:00:00+00:00")
        if mode == "conflict":
            raise ResearchConflictError("Already approved")
        if mode == "wrong_type":
            raise InvalidInterruptPayloadError("Expected clarify answers")
        return {"run_uuid": run_id, "project_uuid": proj_id, "status": "running", "mode": "managed"}

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "respond_research_run", fake_respond)
    _override_auth_and_session(user_id, sess)

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as ac:
            # 402 with {"detail", "resets_at"}
            r_402 = await ac.post(f"/projects/{proj_id}/research/runs/{run_id}/respond", json={"action": "approve"})
            assert r_402.status_code == 402
            body_402 = r_402.json()
            assert "detail" in body_402
            assert body_402["resets_at"] == "2027-01-01T00:00:00+00:00"

            # 409 conflict
            behavior["mode"] = "conflict"
            r_409 = await ac.post(f"/projects/{proj_id}/research/runs/{run_id}/respond", json={"action": "approve"})
            assert r_409.status_code == 409

            # 422 wrong interrupt type
            behavior["mode"] = "wrong_type"
            r_422 = await ac.post(f"/projects/{proj_id}/research/runs/{run_id}/respond", json={"action": "approve"})
            assert r_422.status_code == 422

            # 202 accepted
            behavior["mode"] = "ok"
            r_202 = await ac.post(f"/projects/{proj_id}/research/runs/{run_id}/respond", json={"action": "approve"})
            assert r_202.status_code == 202
    finally:
        main.app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_events_route_streams_and_resumes_from_last_event_id(monkeypatch: pytest.MonkeyPatch) -> None:
    proj_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    sess = _DummySession()

    all_events = [
        {
            "event_id": 1,
            "created_at": datetime(2026, 12, 2, 12, 0, 0, tzinfo=UTC),
            "kind": "analyse_completed",
            "payload": {"question_count": 0},
        },
        {
            "event_id": 2,
            "created_at": datetime(2026, 12, 2, 12, 0, 5, tzinfo=UTC),
            "kind": "run_finished",
            "payload": {"stop_reason": "satisfied"},
        },
    ]

    async def fake_member(*_a: Any, **_kw: Any) -> str:
        return "owner"

    async def fake_get_run(session: Any, *, run_uuid: str, user_uuid: str) -> dict[str, Any]:
        return {"run_uuid": run_uuid, "project_uuid": proj_id, "user_uuid": user_uuid, "status": "completed"}

    async def fake_poll(rid: str, *, after_id: int) -> tuple[list[dict[str, Any]], str]:
        return [e for e in all_events if e["event_id"] > after_id], "completed"

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "get_research_run", fake_get_run)
    monkeypatch.setattr(main, "_poll_research_events_and_status", fake_poll)
    monkeypatch.setattr(main, "_RESEARCH_SSE_POLL_SECONDS", 0.01)
    _override_auth_and_session(user_id, sess)

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as ac:
            # Full stream from 0
            r_all = await ac.get(f"/projects/{proj_id}/research/runs/{run_id}/events")
            assert r_all.status_code == 200
            assert r_all.headers["content-type"].startswith("text/event-stream")
            assert "id: 1\nevent: analyse_completed\ndata: " in r_all.text
            assert "id: 2\nevent: run_finished\ndata: " in r_all.text
            assert "2026-12-02T12:00:00+00:00" in r_all.text

            # Resume via Last-Event-ID header -> only event 2
            r_resume = await ac.get(
                f"/projects/{proj_id}/research/runs/{run_id}/events",
                headers={"Last-Event-ID": "1"},
            )
            assert r_resume.status_code == 200
            assert "id: 1\n" not in r_resume.text
            assert "id: 2\nevent: run_finished\ndata: " in r_resume.text

            # Resume via ?after=1 -> only event 2
            r_after = await ac.get(f"/projects/{proj_id}/research/runs/{run_id}/events?after=1")
            assert r_after.status_code == 200
            assert "id: 1\n" not in r_after.text
            assert "id: 2\nevent: run_finished\ndata: " in r_after.text
    finally:
        main.app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_old_routes_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    proj_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    sess = _DummySession()

    _override_auth_and_session(user_id, sess)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as ac:
            for suffix in ("heartbeat", "step", "pause", "resume"):
                resp = await ac.post(f"/projects/{proj_id}/research/runs/{run_id}/{suffix}", json={})
                assert resp.status_code == 404, f"Old route /{suffix} should be removed (got {resp.status_code})"
    finally:
        main.app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_other_user_cannot_read_run(monkeypatch: pytest.MonkeyPatch) -> None:
    proj_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    other_user = str(uuid.uuid4())
    sess = _DummySession()

    async def fake_member(*_a: Any, **_kw: Any) -> str:
        return "read"

    async def fake_not_owner(*_a: Any, **_kw: Any) -> dict[str, Any]:
        raise PermissionError("Not authorized to access this research run")

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "get_research_run", fake_not_owner)
    monkeypatch.setattr(main, "respond_research_run", fake_not_owner)
    monkeypatch.setattr(main, "stop_research_run", fake_not_owner)
    _override_auth_and_session(other_user, sess)

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as ac:
            assert (await ac.get(f"/projects/{proj_id}/research/runs/{run_id}")).status_code == 404
            assert (await ac.post(f"/projects/{proj_id}/research/runs/{run_id}/respond", json={"action": "approve"})).status_code == 404
            assert (await ac.post(f"/projects/{proj_id}/research/runs/{run_id}/stop")).status_code == 404
            assert (await ac.get(f"/projects/{proj_id}/research/runs/{run_id}/events")).status_code == 404
    finally:
        main.app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_keys_route_resumes_byok_run_after_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    proj_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    sess = _DummySession()
    captured_keys: list[dict[str, str | None]] = []

    async def fake_member(*_a: Any, **_kw: Any) -> str:
        return "owner"

    async def fake_respond(session: Any, **kwargs: Any) -> dict[str, Any]:
        assert kwargs.get("dispatch") is False
        assert kwargs.get("expected_interrupt") == "keys_required"
        sess.events_log.append("respond_keys")
        return {"run_uuid": run_id, "project_uuid": proj_id, "status": "running", "mode": "byok"}

    def fake_launch(rid: str, *, resume: Any, keys: dict[str, str | None]) -> None:
        assert resume is None
        captured_keys.append(dict(keys))
        sess.events_log.append("launch_keys")

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "respond_research_run", fake_respond)
    monkeypatch.setattr(research_svc.detached_research_runner, "launch", fake_launch)
    _override_auth_and_session(user_id, sess)

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as ac:
            resp = await ac.post(
                f"/projects/{proj_id}/research/runs/{run_id}/keys",
                headers={"X-LLM-Api-Key": "sk-or-resumed-key", "X-SerpApi-Key": "serp-resumed-key"},
                json={"model": "custom/model"},
            )
            assert resp.status_code == 202
            assert sess.events_log == ["respond_keys", "commit", "launch_keys"]
            assert captured_keys[0]["byok_api_key"] == "sk-or-resumed-key"
            assert captured_keys[0]["serp_api_key"] == "serp-resumed-key"
            assert "sk-or-resumed-key" not in json.dumps(resp.json())
    finally:
        main.app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_usage_summary_reports_monthly_deep_research_quota(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.kc.modules.usage import service as usage_svc

    class _Res:
        def __init__(self, *, mapping: dict[str, Any] | None = None) -> None:
            self._m = mapping

        def mappings(self) -> _Res:
            return self

        def first(self) -> dict[str, Any] | None:
            return self._m

        def all(self) -> list[dict[str, Any]]:
            return []

    class _Sess:
        async def execute(self, stmt: Any, params: Any = None) -> _Res:
            sql = " ".join(str(stmt).split())
            if "FROM research_runs" in sql:
                return _Res(mapping={"total_runs": 4, "today_runs": 1, "active_runs": 0, "monthly_runs": 1})
            return _Res(mapping={})

    async def fake_limits(*_a: Any, **_kw: Any) -> dict[str, int]:
        return {"serp_per_hour": 10, "serp_per_day": 30, "serp_per_month": 250}

    async def fake_status(*_a: Any, **_kw: Any) -> dict[str, Any]:
        return {"budget": {}}

    monkeypatch.setattr(usage_svc, "get_search_limits", fake_limits)
    monkeypatch.setattr(usage_svc, "get_circuit_breaker_status", fake_status)

    summary = await usage_svc.get_user_usage_summary(_Sess(), "u1")  # type: ignore[arg-type]
    dr = next(r for r in summary["resources"] if r["key"] == "deep_research")
    assert dr["used"] == 1
    assert dr["limit"] == settings.research_monthly_runs
    assert dr["window"] == "monthly"


@pytest.mark.asyncio
async def test_export_research_run_route_supports_all_formats_and_rejects_unfinished(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proj_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    sess = _DummySession()
    state: dict[str, Any] = {
        "run": {
            "run_uuid": run_id,
            "project_uuid": proj_id,
            "user_uuid": user_id,
            "question": "Write an SRS",
            "status": "completed",
            "mode": "managed",
            "model_set": "nvidia",
            "report": {
                "title": "System Requirements Spec",
                "markdown": "# System Requirements Spec\n\n## Overview\n\nGrounded summary.",
                "citations": [{"id": "c1", "type": "chunk", "title": "arch.pdf", "page": 2, "text": "Excerpt"}],
            },
        }
    }

    async def fake_member(*_a: Any, **_kw: Any) -> str:
        return "owner"

    async def fake_get_run(session: Any, *, run_uuid: str, user_uuid: str) -> dict[str, Any]:
        return state["run"]

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "get_research_run", fake_get_run)
    _override_auth_and_session(user_id, sess)

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as ac:
            r_md = await ac.get(f"/projects/{proj_id}/research/runs/{run_id}/export?format=md")
            assert r_md.status_code == 200
            assert "text/markdown" in r_md.headers["content-type"]
            assert "# System Requirements Spec" in r_md.text

            r_txt = await ac.get(f"/projects/{proj_id}/research/runs/{run_id}/export?format=txt")
            assert r_txt.status_code == 200
            assert "System Requirements Spec" in r_txt.text

            r_pdf = await ac.get(f"/projects/{proj_id}/research/runs/{run_id}/export?format=pdf")
            assert r_pdf.status_code == 200
            assert r_pdf.headers["content-type"] == "application/pdf"
            assert r_pdf.content.startswith(b"%PDF")

            r_docx = await ac.get(f"/projects/{proj_id}/research/runs/{run_id}/export?format=docx")
            assert r_docx.status_code == 200
            assert "wordprocessingml" in r_docx.headers["content-type"]
            assert r_docx.content[:2] == b"PK"

            state["run"] = {**state["run"], "status": "running", "report": None}
            r_409 = await ac.get(f"/projects/{proj_id}/research/runs/{run_id}/export?format=pdf")
            assert r_409.status_code == 409
    finally:
        main.app.dependency_overrides.clear()
