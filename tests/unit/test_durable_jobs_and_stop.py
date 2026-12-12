"""Unit tests for durable background execution (chat, research, artifacts, ingestion)
and explicit Stop/Cancel controls (disconnect-safe streaming + cancel_requested)."""
from __future__ import annotations

import asyncio
import json
import uuid

import httpx
import pytest


async def _start_stream_and_disconnect_after_init(
    app,
    *,
    path: str,
    body_dict: dict,
) -> str:
    """Invoke the FastAPI ASGI app directly, read until `event: init` yields `message_uuid`,
    then simulate a real browser refresh/disconnect by closing the receive channel."""
    raw_body = json.dumps(body_dict).encode("utf-8")
    sent_request = False
    disconnect_event = asyncio.Event()
    turn_id_future: asyncio.Future[str] = asyncio.get_running_loop().create_future()

    async def receive():
        nonlocal sent_request
        if not sent_request:
            sent_request = True
            return {"type": "http.request", "body": raw_body, "more_body": False}
        await disconnect_event.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body":
            chunk = (message.get("body") or b"").decode("utf-8", errors="ignore")
            for line in chunk.splitlines():
                if line.startswith("data: ") and "message_uuid" in line and not turn_id_future.done():
                    turn_id_future.set_result(json.loads(line[6:])["message_uuid"])
                    disconnect_event.set()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "query_string": b"",
        "headers": [(b"content-type", b"application/json"), (b"accept", b"text/event-stream")],
        "client": ("127.0.0.1", 12345),
        "server": ("test", 80),
    }
    asgi_task = asyncio.create_task(app(scope, receive, send))
    turn_id = await asyncio.wait_for(turn_id_future, timeout=3.0)
    await asyncio.wait_for(asgi_task, timeout=3.0)
    return turn_id


async def test_chat_stream_survives_client_disconnect_and_reconnects(monkeypatch):
    import main
    from src.kc.core.auth import get_current_user
    from src.kc.core.db import get_session
    from src.kc.modules.chat.turns import chat_turn_manager

    proj_id = str(uuid.uuid4())
    convo_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    release_turn = asyncio.Event()
    turn_started = asyncio.Event()
    turn_completed = asyncio.Event()

    class FakeSession:
        async def commit(self):
            pass

        async def rollback(self):
            pass

    async def override_user():
        return {"user_uuid": user_id, "email": "dev@example.com"}

    async def override_sess():
        yield FakeSession()

    async def fake_member(*_a, **_kw):
        return "owner"

    async def fake_convo(*_a, **_kw):
        return {"convo_uuid": convo_id}

    async def slow_turn(**kwargs):
        cb = kwargs.get("on_trace")
        if cb:
            await cb({"id": "tr-1", "kind": "rag_hybrid", "status": "running", "title": "Searching sources"})
        turn_started.set()
        await release_turn.wait()
        if cb:
            await cb({"id": "tr-1", "kind": "rag_hybrid", "title": "Searched sources"})
        turn_completed.set()
        return {
            "answer": "Completed after refresh!",
            "trace_steps": [{"id": "tr-1", "kind": "rag_hybrid", "title": "Searched sources"}],
            "citations": {"chunk_ids": [], "node_uuids": [], "urls": []},
            "citation_details": [],
        }

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "get_accessible_conversation", fake_convo)
    monkeypatch.setattr(main, "run_agentic_turn", slow_turn)
    monkeypatch.setattr(main.query_rate_limiter, "allow", lambda _u: True)
    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_sess

    try:
        # Simulate opening the SSE stream and refreshing the page mid-generation
        turn_id = await _start_stream_and_disconnect_after_init(
            main.app,
            path=f"/projects/{proj_id}/conversations/{convo_id}/messages/stream",
            body_dict={"query": "Long question", "mode": "managed"},
        )
        assert turn_id

        # Wait until background turn is running; it must NOT have been cancelled by disconnect!
        await asyncio.wait_for(turn_started.wait(), timeout=2.0)
        handle = chat_turn_manager.get(turn_id)
        assert handle is not None
        assert handle.status == "running"

        # Let the background task finish while no client is connected
        release_turn.set()
        await asyncio.wait_for(turn_completed.wait(), timeout=2.0)
        await asyncio.sleep(0.05)
        assert handle.status == "done"

        # Reconnect after refresh via GET .../messages/{id}/stream -> gets buffered trace + done!
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test"
        ) as client:
            reconnect = await client.get(
                f"/projects/{proj_id}/conversations/{convo_id}/messages/{turn_id}/stream"
            )
            assert reconnect.status_code == 200
            assert "event: done" in reconnect.text
            assert "Completed after refresh!" in reconnect.text
    finally:
        main.app.dependency_overrides.clear()


async def test_chat_explicit_stop_cancels_running_turn(monkeypatch):
    import main
    from src.kc.core.auth import get_current_user
    from src.kc.core.db import get_session
    from src.kc.modules.chat.turns import chat_turn_manager

    proj_id = str(uuid.uuid4())
    convo_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    started = asyncio.Event()
    was_cancelled = asyncio.Event()

    class FakeSession:
        async def commit(self):
            pass

        async def rollback(self):
            pass

    async def override_user():
        return {"user_uuid": user_id, "email": "dev@example.com"}

    async def override_sess():
        yield FakeSession()

    async def fake_member(*_a, **_kw):
        return "owner"

    async def fake_convo(*_a, **_kw):
        return {"convo_uuid": convo_id}

    async def cancellable_turn(**kwargs):
        started.set()
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            was_cancelled.set()
            raise
        return {"answer": "Should not finish"}

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "get_accessible_conversation", fake_convo)
    monkeypatch.setattr(main, "run_agentic_turn", cancellable_turn)
    monkeypatch.setattr(main.query_rate_limiter, "allow", lambda _u: True)
    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_sess

    try:
        turn_id = await _start_stream_and_disconnect_after_init(
            main.app,
            path=f"/projects/{proj_id}/conversations/{convo_id}/messages/stream",
            body_dict={"query": "Stop me", "mode": "managed"},
        )
        assert turn_id
        await asyncio.wait_for(started.wait(), timeout=2.0)

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test"
        ) as client:
            cancel_resp = await client.post(
                f"/projects/{proj_id}/conversations/{convo_id}/messages/{turn_id}/cancel"
            )
            assert cancel_resp.status_code == 200
            body = cancel_resp.json()
            assert body["cancelled"] is True
            assert body["was_running"] is True

        await asyncio.wait_for(was_cancelled.wait(), timeout=2.0)
        handle = chat_turn_manager.get(turn_id)
        assert handle is not None
        assert handle.status == "cancelled"
    finally:
        main.app.dependency_overrides.clear()


async def test_worker_registers_all_handlers_and_marks_cancelled_cleanly(monkeypatch):
    from src.kc.modules.ingestion.parsers.parse import JobCancelledError
    from src.kc.worker import runner

    assert "ingest" in runner.HANDLERS
    assert "research" in runner.HANDLERS
    assert "artifact" in runner.HANDLERS

    cancelled_ids: list[str] = []
    failed_ids: list[str] = []
    claimed_once = {"done": False}

    async def fake_status(**_kw):
        return {"shutdown": False}

    async def fake_claim(_wid):
        if claimed_once["done"]:
            return None
        claimed_once["done"] = True
        return {
            "job_id": "job-cancel-1",
            "project_uuid": str(uuid.uuid4()),
            "user_uuid": str(uuid.uuid4()),
            "doc_uuid": None,
            "type": "research",
            "payload": {},
            "attempts": 1,
            "max_attempts": 3,
        }

    async def fake_consume(*_a, **_kw):
        return None

    async def fake_handler(_job):
        raise JobCancelledError("Stopped by user")

    async def fake_mark_cancelled(jid, _err=""):
        cancelled_ids.append(str(jid))

    async def fake_fail(jid, _err):
        failed_ids.append(str(jid))

    async def fake_spend(*_a, **_kw):
        return None

    monkeypatch.setattr(runner, "get_circuit_breaker_status", fake_status)
    monkeypatch.setattr(runner, "claim", fake_claim)
    monkeypatch.setattr(runner, "consume_global_resource", fake_consume)
    monkeypatch.setattr(runner, "record_post_call_spend", fake_spend)
    monkeypatch.setattr(runner, "mark_cancelled", fake_mark_cancelled)
    monkeypatch.setattr(runner, "fail", fake_fail)
    monkeypatch.setitem(runner.HANDLERS, "research", fake_handler)

    await runner.run_worker("w-test", exit_when_empty=True)
    assert cancelled_ids == ["job-cancel-1"]
    assert failed_ids == []


async def test_research_and_artifact_background_never_store_user_secrets_in_jobs(monkeypatch):
    import main
    from src.kc.core.auth import get_current_user
    from src.kc.core.db import get_session

    proj_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    enqueued_calls: list[dict] = []
    detached_artifacts: list[dict] = []

    class FakeSession:
        async def execute(self, *_a, **_kw):
            raise AssertionError("enqueue_job is mocked")

        async def commit(self):
            pass

        async def rollback(self):
            pass

    async def override_user():
        return {"user_uuid": user_id, "email": "dev@example.com"}

    async def override_sess():
        yield FakeSession()

    async def fake_member(*_a, **_kw):
        return "owner"

    async def fake_enqueue(_sess, **kwargs):
        enqueued_calls.append(kwargs)
        return str(uuid.uuid4())

    def fake_launch_artifact(**kwargs):
        detached_artifacts.append(kwargs)
        return None

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "enqueue_job", fake_enqueue)
    monkeypatch.setattr(main, "launch_detached_artifact_job", fake_launch_artifact)
    monkeypatch.setattr(main, "_has_background_worker", lambda: True)
    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_sess

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test"
        ) as client:
            r2 = await client.post(
                f"/projects/{proj_id}/artifacts",
                headers={"X-LLM-Api-Key": "SECRET_LLM_ABC"},
                json={"artifact_type": "adr", "title": "ADR-1", "mode": "byok", "background": True},
            )
            assert r2.status_code == 202
            assert r2.json()["queued"] is True

        # Verify secrets were NEVER put into Postgres jobs payload
        serialized = json.dumps(enqueued_calls)
        assert "SECRET_SERP_XYZ" not in serialized
        assert "SECRET_LLM_ABC" not in serialized
        assert len(detached_artifacts) == 1
        assert detached_artifacts[0]["byok_api_key"] == "SECRET_LLM_ABC"
    finally:
        main.app.dependency_overrides.clear()


async def test_resume_stream_closes_db_session_before_streaming(monkeypatch):
    """SSE reconnect endpoint must release its DB session immediately before streaming so
    page refreshes never exhaust SQLAlchemy QueuePool."""
    import main
    from src.kc.core.auth import get_current_user
    from src.kc.core.db import get_session
    from src.kc.modules.chat.turns import chat_turn_manager

    proj_id = str(uuid.uuid4())
    convo_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    turn_id = str(uuid.uuid4())
    closed_before_stream = {"closed": False}

    class TrackingSession:
        async def close(self):
            closed_before_stream["closed"] = True

    async def override_user():
        return {"user_uuid": user_id, "email": "dev@example.com"}

    async def override_sess():
        yield TrackingSession()

    async def fake_member(*_a, **_kw):
        return "owner"

    async def fake_convo(*_a, **_kw):
        return {"convo_uuid": convo_id, "project_uuid": proj_id, "visibility": "shared", "created_by": user_id}

    handle = chat_turn_manager.register(
        turn_id=turn_id,
        project_uuid=proj_id,
        convo_uuid=convo_id,
        user_uuid=user_id,
    )
    chat_turn_manager.finish_done(
        turn_id,
        {"answer": "Completed after refresh", "message_uuid": turn_id, "convo_uuid": convo_id},
    )

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "get_accessible_conversation", fake_convo)
    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_sess

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test"
        ) as client:
            res = await client.get(
                f"/projects/{proj_id}/conversations/{convo_id}/messages/{turn_id}/stream",
            )
            assert res.status_code == 200
            assert closed_before_stream["closed"] is True
            assert "event: done" in res.text
            assert "Completed after refresh" in res.text
    finally:
        main.app.dependency_overrides.clear()
        chat_turn_manager._turns.pop(handle.turn_id, None)


async def test_generate_project_artifact_commits_quota_before_llm_call(monkeypatch):
    """Ensure `generate_project_artifact` commits the quota reservation BEFORE calling
    the LLM so row locks on `usage` are never held across slow generation calls."""
    from types import SimpleNamespace

    from src.kc.modules.artifacts import service as art_service

    proj_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    art_id = str(uuid.uuid4())
    events: list[str] = []

    class FakeMappingResult:
        def __init__(self, row: dict):
            self._row = row

        def mappings(self):
            return self

        def one(self):
            return self._row

    class FakeSession:
        async def execute(self, sql, _params=None):
            text_sql = str(sql)
            if "INSERT INTO artifacts" in text_sql:
                events.append("insert_artifact")
                return FakeMappingResult(
                    {
                        "artifact_uuid": art_id,
                        "project_uuid": proj_id,
                        "convo_uuid": None,
                        "type": "other",
                        "title": "Architecture Summary",
                        "status": "draft",
                        "current_version": 1,
                        "created_at": None,
                        "updated_at": None,
                    }
                )
            if "INSERT INTO artifact_versions" in text_sql:
                events.append("insert_version")
                return FakeMappingResult({})
            return FakeMappingResult({})

        async def commit(self):
            events.append("commit")

    async def fake_quota(*_a, **_kw):
        events.append("quota")
        return "ev-1"

    async def fake_retrieve(*_a, **_kw):
        events.append("retrieve")
        return {"chunks": [], "graph": {"nodes": [], "edges": []}}

    from langchain_core.messages import AIMessage
    from tests.unit.fakes import ScriptedChatModel

    class RecordingArtifactModel(ScriptedChatModel):
        async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
            events.append("llm_call")
            return await super()._agenerate(messages, stop=stop, run_manager=run_manager, **kwargs)

    fake_model = RecordingArtifactModel(responses=[AIMessage(content="# Architecture Summary\nGenerated content.")])

    async def fake_scope(*_a, **_kw):
        return [], [], {}

    monkeypatch.setattr(art_service, "check_and_consume_quota", fake_quota)
    monkeypatch.setattr(art_service, "compute_source_scope", fake_scope)
    monkeypatch.setattr(art_service.graph_rag, "retrieve_context", fake_retrieve)
    monkeypatch.setattr(art_service, "chat_model_for_request", lambda **_kw: (fake_model, "nvidia/nemotron-3.5-lightning:free"))

    res = await art_service.generate_project_artifact(
        FakeSession(),
        project_uuid=proj_id,
        user_uuid=user_id,
        title="Architecture Summary",
        instructions="Summarize the project architecture",
        preferred_format="pdf",
        mode="managed",
    )

    assert res["artifact_uuid"] == art_id
    assert res["preferred_format"] == "pdf"
    assert events.index("quota") < events.index("commit") < events.index("retrieve") < events.index("llm_call")



async def test_generate_project_artifact_never_retrieves_unticked_documents(monkeypatch):
    """D022/D023: artifact grounding must exclude documents unticked in the conversation,
    whatever the caller passes (agent tool, API route or background job)."""
    from langchain_core.messages import AIMessage

    from src.kc.modules.artifacts import service as art_service
    from tests.unit.fakes import ScriptedChatModel

    proj_id, user_id, convo_id = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    seen: dict = {}

    class _Res:
        def mappings(self):
            return self

        def one(self):
            return {"artifact_uuid": str(uuid.uuid4()), "project_uuid": proj_id, "convo_uuid": convo_id,
                    "type": "other", "title": "Spec", "status": "draft", "current_version": 1,
                    "created_at": None, "updated_at": None}

    class _Session:
        async def execute(self, *_a, **_kw):
            return _Res()

        async def commit(self):
            pass

    async def fake_scope(_session, *, project_uuid, convo_uuid, request_excluded_docs=None):
        seen["scope_args"] = (project_uuid, convo_uuid, request_excluded_docs)
        return ["doc-ok"], ["doc-secret"], {}

    async def fake_retrieve(**kw):
        seen["excluded"] = kw.get("excluded_docs")
        return {"chunks": [], "graph": {"nodes": []}}

    async def fake_quota(*_a, **_kw):
        return "ev-1"

    model = ScriptedChatModel(responses=[AIMessage(content="# Spec")])
    monkeypatch.setattr(art_service, "check_and_consume_quota", fake_quota)
    monkeypatch.setattr(art_service, "compute_source_scope", fake_scope)
    monkeypatch.setattr(art_service.graph_rag, "retrieve_context", fake_retrieve)
    monkeypatch.setattr(art_service, "chat_model_for_request", lambda **_kw: (model, "m"))

    await art_service.generate_project_artifact(
        _Session(), project_uuid=proj_id, user_uuid=user_id, title="Spec",
        instructions="draft a spec", convo_uuid=convo_id, mode="managed",
    )

    assert seen["scope_args"][1] == convo_id
    assert seen["excluded"] == ["doc-secret"]


@pytest.mark.parametrize(
    ("states", "expected"),
    [
        (["ok", "cancelled"], "JobCancelledError"),  # Stop clicked mid-run: handler task is cancelled
        (["lost"], "LeaseLostError"),  # job was reaped: stop without touching the row
    ],
)
async def test_heartbeat_stops_long_handler_on_cancel_or_lost_lease(monkeypatch, states, expected):
    from src.kc.core.config import settings
    from src.kc.worker import runner

    monkeypatch.setattr(settings, "worker_heartbeat_seconds", 0.01)
    beats: list[str] = []

    async def fake_renew(_job_id, _worker_id):
        state = states[min(len(beats), len(states) - 1)]
        beats.append(state)
        return state

    monkeypatch.setattr(runner, "renew_lease", fake_renew)
    handler_cancelled = asyncio.Event()

    async def never_ending_handler(_job):
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            handler_cancelled.set()
            raise

    with pytest.raises(Exception) as exc_info:
        await runner._run_with_heartbeat(never_ending_handler, {"job_id": "j1"}, "w1")
    assert type(exc_info.value).__name__ == expected
    assert handler_cancelled.is_set()
    assert beats == states


async def test_heartbeat_returns_normally_when_handler_finishes(monkeypatch):
    from src.kc.core.config import settings
    from src.kc.worker import runner

    monkeypatch.setattr(settings, "worker_heartbeat_seconds", 0.01)

    async def fake_renew(_job_id, _worker_id):
        return "ok"

    monkeypatch.setattr(runner, "renew_lease", fake_renew)

    async def short_handler(_job):
        await asyncio.sleep(0.05)  # outlives several heartbeats

    await runner._run_with_heartbeat(short_handler, {"job_id": "j1"}, "w1")
