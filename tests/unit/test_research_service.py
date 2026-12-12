"""Unit tests for checkpointed deep-research service, quotas, interrupts, and worker tick (Plan 2 Task 9)."""
from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from src.kc.core.config import settings
from src.kc.modules.research import events as events_mod
from src.kc.modules.research import service as research_svc
from src.kc.modules.research.service import (
    ResearchConflictError,
    ResearchQuotaError,
    advance_run,
    create_run,
    requeue_due_paused_runs,
    respond,
)


class _FakeResult:
    def __init__(
        self,
        *,
        scalar: Any = None,
        mapping: dict[str, Any] | None = None,
        mappings: list[dict[str, Any]] | None = None,
    ) -> None:
        self._scalar = scalar
        self._mapping = mapping
        self._mappings = mappings if mappings is not None else ([mapping] if mapping is not None else [])

    def scalar_one_or_none(self) -> Any:
        return self._scalar

    def scalar_one(self) -> Any:
        return self._scalar

    def scalar(self) -> Any:
        return self._scalar

    def mappings(self) -> _FakeResult:
        return self

    def first(self) -> dict[str, Any] | None:
        return self._mapping

    def one(self) -> dict[str, Any]:
        assert self._mapping is not None
        return self._mapping

    def all(self) -> list[dict[str, Any]]:
        return list(self._mappings)


class _FakeResearchDB:
    """In-memory SQL session double tracking research_runs, jobs, and user row locks."""

    def __init__(self) -> None:
        self.runs: dict[str, dict[str, Any]] = {}
        self.jobs: list[dict[str, Any]] = []
        self.events: list[dict[str, Any]] = []
        self.locked_users: list[str] = []
        self.committed: int = 0

    async def commit(self) -> None:
        self.committed += 1

    async def rollback(self) -> None:
        pass

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _FakeResult:
        sql = " ".join(str(stmt).split())
        p = params or {}

        if "SELECT role FROM project_members" in sql:
            return _FakeResult(scalar="owner")

        if "SELECT 1 FROM users WHERE user_uuid = :u FOR UPDATE" in sql:
            self.locked_users.append(str(p["u"]))
            return _FakeResult(scalar=1)

        if "SELECT COUNT(*) FROM research_runs" in sql and "approved_at IS NULL" in sql:
            uid = str(p["u"])
            day_start = p["day_start"]
            cnt = sum(
                1
                for r in self.runs.values()
                if r["user_uuid"] == uid and r.get("approved_at") is None and r["created_at"] >= day_start
            )
            return _FakeResult(scalar=cnt)

        if "SELECT COUNT(*) FROM research_runs" in sql and "quota_consumed_at" in sql:
            uid = str(p["u"])
            month_start = p["month_start"]
            cnt = sum(
                1
                for r in self.runs.values()
                if r["user_uuid"] == uid
                and r.get("quota_consumed_at") is not None
                and r["quota_consumed_at"] >= month_start
                and r.get("quota_refunded_at") is None
            )
            return _FakeResult(scalar=cnt)

        if "INSERT INTO conversations" in sql:
            now = datetime.now(UTC)
            return _FakeResult(
                mapping={
                    "convo_uuid": str(uuid.uuid4()),
                    "project_uuid": str(p["p"]),
                    "created_by": str(p["u"]),
                    "title": p["t"],
                    "visibility": p["v"],
                    "created_at": now,
                    "updated_at": now,
                }
            )

        if "INSERT INTO research_runs" in sql:
            now = datetime.now(UTC)
            rid = str(uuid.uuid4())
            row = {
                "run_uuid": rid,
                "project_uuid": str(p["p"]),
                "convo_uuid": str(p["c"]),
                "user_uuid": str(p["u"]),
                "question": p["q"],
                "status": "drafting",
                "mode": p["mode"],
                "model_set": p["ms"],
                "web_enabled": bool(p["web"]),
                "source_scope": json.loads(p["scope"]),
                "search_source": p["ss"],
                "pending_interrupt": None,
                "report": None,
                "stop_reason": None,
                "approved_at": None,
                "quota_consumed_at": None,
                "quota_refunded_at": None,
                "resume_after": None,
                "created_at": now,
                "updated_at": now,
                "finished_at": None,
                "expires_at": p["exp"],
            }
            self.runs[rid] = row
            return _FakeResult(mapping=dict(row))

        if "SELECT * FROM research_runs WHERE run_uuid = :r" in sql:
            row = self.runs.get(str(p["r"]))
            return _FakeResult(mapping=dict(row) if row is not None else None)

        if "SELECT run_uuid, project_uuid, user_uuid, resume_after FROM research_runs" in sql:
            now = datetime.now(UTC)
            due = [
                {
                    "run_uuid": r["run_uuid"],
                    "project_uuid": r["project_uuid"],
                    "user_uuid": r["user_uuid"],
                    "resume_after": r["resume_after"],
                }
                for r in self.runs.values()
                if r["status"] == "paused"
                and r.get("mode") == "managed"
                and r.get("resume_after") is not None
                and r["resume_after"] <= now
            ]
            return _FakeResult(mappings=due)

        if "UPDATE research_runs SET" in sql:
            rid = str(p["r"])
            row = self.runs[rid]
            if "status NOT IN ('completed', 'cancelled', 'failed')" in sql and row["status"] in (
                "completed",
                "cancelled",
                "failed",
            ):
                return _FakeResult()
            now = datetime.now(UTC)
            if "approved_at = now()" in sql:
                row["approved_at"] = now
            if "quota_consumed_at = now()" in sql:
                row["quota_consumed_at"] = now
            if (
                "quota_refunded_at = CASE" in sql
                and row.get("quota_consumed_at") is not None
                and row.get("quota_refunded_at") is None
                and row.get("report") is None
            ):
                row["quota_refunded_at"] = now
            if "status = :st" in sql:
                row["status"] = p["st"]
            elif "status = 'running'" in sql:
                row["status"] = "running"
            elif "status = 'drafting'" in sql:
                row["status"] = "drafting"
            elif "status = 'paused'" in sql:
                row["status"] = "paused"
            elif "status = 'failed'" in sql:
                row["status"] = "failed"
            elif "status = 'completed'" in sql:
                row["status"] = "completed"
            elif "status = 'awaiting_input'" in sql:
                row["status"] = "awaiting_input"
            if "pending_interrupt = NULL" in sql:
                row["pending_interrupt"] = None
            elif "pending_interrupt = CAST(:pi AS jsonb)" in sql:
                row["pending_interrupt"] = json.loads(p["pi"]) if p["pi"] is not None else None
            if "resume_after = NULL" in sql:
                row["resume_after"] = None
            elif "resume_after = :ra" in sql:
                row["resume_after"] = p["ra"]
            if "report = CAST(:rep AS jsonb)" in sql:
                row["report"] = json.loads(p["rep"]) if p["rep"] is not None else None
            if "stop_reason = :sr" in sql:
                row["stop_reason"] = p["sr"]
            if "plan = COALESCE(plan" in sql:
                existing_plan = dict(row.get("plan") or {})
                existing_plan.update(json.loads(p["plan_patch"]))
                row["plan"] = existing_plan
            if "finished_at = now()" in sql:
                row["finished_at"] = now
            row["updated_at"] = now
            return _FakeResult(mapping=dict(row))

        if "INSERT INTO jobs" in sql:
            jid = str(uuid.uuid4())
            self.jobs.append(
                {
                    "job_id": jid,
                    "project_uuid": p["pid"],
                    "user_uuid": p["uid"],
                    "type": p["jtype"],
                    "payload": json.loads(p["payload"]) if p.get("payload") else None,
                    "idempotency_key": p.get("key"),
                }
            )
            return _FakeResult(scalar=jid)

        if "INSERT INTO research_events" in sql:
            self.events.append(
                {
                    "run_uuid": str(p["run"]),
                    "kind": str(p["kind"]),
                    "payload": json.loads(p["payload"]) if p.get("payload") else None,
                }
            )
            return _FakeResult()

        return _FakeResult()


class _SessionCtx:
    def __init__(self, db: _FakeResearchDB) -> None:
        self._db = db

    async def __aenter__(self) -> _FakeResearchDB:
        return self._db

    async def __aexit__(self, *args: object) -> None:
        return None


def _patch_common(monkeypatch: pytest.MonkeyPatch, db: _FakeResearchDB) -> list[dict[str, Any]]:
    detached_launches: list[dict[str, Any]] = []

    async def fake_scope(session, *, project_uuid, convo_uuid=None, request_excluded_docs=None):
        return ["doc-1"], [], {"doc-1": {"doc_uuid": "doc-1", "filename": "arch.pdf"}}

    async def fake_emit(
        run_uuid: str,
        kind: str,
        payload: dict[str, Any],
        *,
        session: Any = None,
    ) -> None:
        pass

    async def fake_trigger() -> None:
        pass

    def fake_launch(run_uuid: str, *, resume: dict[str, Any] | None, keys: dict[str, str | None]) -> None:
        detached_launches.append({"run_uuid": run_uuid, "resume": resume, "keys": dict(keys)})

    monkeypatch.setattr(research_svc, "compute_source_scope", fake_scope)
    monkeypatch.setattr(research_svc, "trigger_worker", fake_trigger)
    monkeypatch.setattr(research_svc, "SessionLocal", lambda: _SessionCtx(db))
    monkeypatch.setattr(research_svc.detached_research_runner, "launch", fake_launch)
    monkeypatch.setattr(events_mod, "emit", fake_emit)
    return detached_launches


@pytest.mark.asyncio
async def test_create_requires_model_set(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _FakeResearchDB()
    _patch_common(monkeypatch, db)

    with pytest.raises(ValueError, match="model_set"):
        await create_run(
            db,  # type: ignore[arg-type]
            project_uuid="p1",
            user_uuid="u1",
            convo_uuid="c1",
            question="Audit architecture",
            model_set=None,
            mode="managed",
            web_enabled=False,
            excluded_docs=[],
        )

    with pytest.raises(ValueError, match="model_set"):
        await create_run(
            db,  # type: ignore[arg-type]
            project_uuid="p1",
            user_uuid="u1",
            convo_uuid="c1",
            question="Audit architecture",
            model_set="openai",
            mode="managed",
            web_enabled=False,
            excluded_docs=[],
        )


@pytest.mark.asyncio
async def test_plan_draft_limit_per_day(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _FakeResearchDB()
    _patch_common(monkeypatch, db)
    monkeypatch.setattr(settings, "research_plan_drafts_per_day", 2)

    for idx in range(2):
        r = await create_run(
            db,  # type: ignore[arg-type]
            project_uuid="p1",
            user_uuid="u1",
            convo_uuid="c1",
            question=f"Question {idx}",
            model_set="nvidia",
            mode="managed",
            web_enabled=False,
            excluded_docs=[],
        )
        assert r["status"] == "drafting"

    # Third unapproved draft today (even if earlier one is cancelled) hits daily draft cap.
    first_id = next(iter(db.runs))
    db.runs[first_id]["status"] = "cancelled"
    with pytest.raises(ResearchQuotaError) as exc_info:
        await create_run(
            db,  # type: ignore[arg-type]
            project_uuid="p1",
            user_uuid="u1",
            convo_uuid="c1",
            question="Question 3",
            model_set="nvidia",
            mode="managed",
            web_enabled=False,
            excluded_docs=[],
        )
    assert exc_info.value.resets_at


@pytest.mark.asyncio
async def test_second_approval_conflicts(monkeypatch: pytest.MonkeyPatch) -> None:
    # Review Focus 2: double approval -> first consumes quota, second raises ResearchConflictError (409).
    db = _FakeResearchDB()
    _patch_common(monkeypatch, db)

    run = await create_run(
        db,  # type: ignore[arg-type]
        project_uuid="p1",
        user_uuid="u1",
        convo_uuid="c1",
        question="Analyze DB",
        model_set="gemini",
        mode="managed",
        web_enabled=False,
        excluded_docs=[],
    )
    rid = run["run_uuid"]
    db.runs[rid]["status"] = "awaiting_input"
    db.runs[rid]["pending_interrupt"] = {"type": "approve_plan", "requirements": [], "tasks": [], "violations": []}

    approved = await respond(
        db,  # type: ignore[arg-type]
        run_uuid=rid,
        user_uuid="u1",
        payload={"action": "approve"},
    )
    assert approved["status"] == "running"
    assert approved["approved_at"] is not None
    assert approved["quota_consumed_at"] is not None
    assert db.locked_users == ["u1"]

    with pytest.raises(ResearchConflictError):
        await respond(
            db,  # type: ignore[arg-type]
            run_uuid=rid,
            user_uuid="u1",
            payload={"action": "approve"},
        )


@pytest.mark.asyncio
async def test_monthly_quota_exhausted_returns_quota_error(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _FakeResearchDB()
    _patch_common(monkeypatch, db)
    monkeypatch.setattr(settings, "research_monthly_runs", 1)

    # Prior managed run already consumed quota this UTC month.
    r1 = await create_run(
        db,  # type: ignore[arg-type]
        project_uuid="p1",
        user_uuid="u1",
        convo_uuid="c1",
        question="First run",
        model_set="nvidia",
        mode="managed",
        web_enabled=False,
        excluded_docs=[],
    )
    db.runs[r1["run_uuid"]]["approved_at"] = datetime.now(UTC)
    db.runs[r1["run_uuid"]]["quota_consumed_at"] = datetime.now(UTC)

    r2 = await create_run(
        db,  # type: ignore[arg-type]
        project_uuid="p1",
        user_uuid="u1",
        convo_uuid="c1",
        question="Second run",
        model_set="nvidia",
        mode="managed",
        web_enabled=False,
        excluded_docs=[],
    )
    rid2 = r2["run_uuid"]
    db.runs[rid2]["status"] = "awaiting_input"
    db.runs[rid2]["pending_interrupt"] = {"type": "approve_plan", "requirements": [], "tasks": [], "violations": []}

    with pytest.raises(ResearchQuotaError) as exc_info:
        await respond(
            db,  # type: ignore[arg-type]
            run_uuid=rid2,
            user_uuid="u1",
            payload={"action": "approve"},
        )
    assert "T00:00:00" in exc_info.value.resets_at
    assert db.runs[rid2]["approved_at"] is None
    assert db.runs[rid2]["quota_consumed_at"] is None
    assert "u1" in db.locked_users


@pytest.mark.asyncio
async def test_byok_run_does_not_consume_monthly_quota(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _FakeResearchDB()
    detached = _patch_common(monkeypatch, db)
    monkeypatch.setattr(settings, "research_monthly_runs", 1)

    # Exhaust managed monthly quota first.
    db.runs["prev-managed"] = {
        "run_uuid": "prev-managed",
        "project_uuid": "p1",
        "convo_uuid": "c1",
        "user_uuid": "u1",
        "question": "Old",
        "status": "completed",
        "mode": "managed",
        "model_set": "nvidia",
        "web_enabled": False,
        "source_scope": [],
        "approved_at": datetime.now(UTC),
        "quota_consumed_at": datetime.now(UTC),
        "quota_refunded_at": None,
        "created_at": datetime.now(UTC),
    }

    run = await create_run(
        db,  # type: ignore[arg-type]
        project_uuid="p1",
        user_uuid="u1",
        convo_uuid="c1",
        question="BYOK audit",
        model_set="nvidia",
        mode="byok",
        web_enabled=False,
        excluded_docs=[],
        byok_model="custom/model",
        byok_api_key="sk-or-BYOK-SECRET",
    )
    rid = run["run_uuid"]
    # BYOK run uses detached runner, NEVER enqueues a Postgres job with secrets.
    assert db.jobs == []
    assert len(detached) == 1
    assert detached[0]["keys"]["byok_api_key"] == "sk-or-BYOK-SECRET"
    assert "sk-or-BYOK-SECRET" not in json.dumps(db.runs[rid], default=str)

    db.runs[rid]["status"] = "awaiting_input"
    db.runs[rid]["pending_interrupt"] = {"type": "approve_plan", "requirements": [], "tasks": [], "violations": []}
    approved = await respond(
        db,  # type: ignore[arg-type]
        run_uuid=rid,
        user_uuid="u1",
        payload={"action": "approve"},
        byok_model="custom/model",
        byok_api_key="sk-or-BYOK-SECRET",
    )
    assert approved["approved_at"] is not None
    assert approved["quota_consumed_at"] is None

    # Ruling 5: if advance_run is invoked for BYOK without keys in memory, pause with keys_required.
    await advance_run(rid, resume=None, keys={})
    assert db.runs[rid]["status"] == "paused"
    assert db.runs[rid]["pending_interrupt"] == {"type": "keys_required"}


@pytest.mark.asyncio
async def test_failed_run_refunds_quota(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _FakeResearchDB()
    _patch_common(monkeypatch, db)

    run = await create_run(
        db,  # type: ignore[arg-type]
        project_uuid="p1",
        user_uuid="u1",
        convo_uuid="c1",
        question="Will fail mid-run",
        model_set="nvidia",
        mode="managed",
        web_enabled=False,
        excluded_docs=[],
    )
    rid = run["run_uuid"]
    db.runs[rid]["approved_at"] = datetime.now(UTC)
    db.runs[rid]["quota_consumed_at"] = datetime.now(UTC)
    db.runs[rid]["status"] = "running"

    class _FakeCheckpointer:
        async def aget_tuple(self, cfg: Any) -> None:
            return None

    class _ExplodingGraph:
        async def ainvoke(self, inp: Any, *, config: Any, context: Any) -> Any:
            raise RuntimeError("upstream model crashed")

    async def fake_cp() -> _FakeCheckpointer:
        return _FakeCheckpointer()

    async def fake_tier_map(session: Any, *, user_uuid: str, set_name: str) -> dict[str, str]:
        return {"light": "L", "medium": "M", "reasoning": "R"}

    monkeypatch.setattr(research_svc, "get_checkpointer", fake_cp)
    monkeypatch.setattr(research_svc, "build_research_graph", lambda cp: _ExplodingGraph())
    monkeypatch.setattr(research_svc, "load_user_tier_map", fake_tier_map)

    await advance_run(rid, resume=None, keys={})

    assert db.runs[rid]["status"] == "failed"
    assert db.runs[rid]["quota_refunded_at"] is not None
    assert db.runs[rid]["report"] is None


@pytest.mark.asyncio
async def test_respond_rejects_payload_for_wrong_interrupt_type(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _FakeResearchDB()
    _patch_common(monkeypatch, db)

    run = await create_run(
        db,  # type: ignore[arg-type]
        project_uuid="p1",
        user_uuid="u1",
        convo_uuid="c1",
        question="Clarify test",
        model_set="nvidia",
        mode="managed",
        web_enabled=False,
        excluded_docs=[],
    )
    rid = run["run_uuid"]
    db.runs[rid]["status"] = "awaiting_input"
    db.runs[rid]["pending_interrupt"] = {"type": "clarify", "questions": ["Which service?"]}

    # Sending approve_plan payload while awaiting clarify -> ValueError.
    with pytest.raises(ValueError, match="clarify"):
        await respond(db, run_uuid=rid, user_uuid="u1", payload={"action": "approve"})  # type: ignore[arg-type]

    # Sending wait choice while awaiting run_budget cap_hit (only report_now allowed) -> ValueError.
    db.runs[rid]["pending_interrupt"] = {"type": "cap_hit", "reason": "run_budget", "options": ["report_now"]}
    with pytest.raises(ValueError, match="cap_hit"):
        await respond(db, run_uuid=rid, user_uuid="u1", payload={"action": "wait"})  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_wait_choice_sets_resume_after_and_tick_requeues(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _FakeResearchDB()
    _patch_common(monkeypatch, db)

    run = await create_run(
        db,  # type: ignore[arg-type]
        project_uuid="p1",
        user_uuid="u1",
        convo_uuid="c1",
        question="Global cap wait test",
        model_set="nvidia",
        mode="managed",
        web_enabled=False,
        excluded_docs=[],
    )
    rid = run["run_uuid"]
    db.jobs.clear()

    past_reset = (datetime.now(UTC) - timedelta(minutes=1)).replace(microsecond=0)
    db.runs[rid]["status"] = "awaiting_input"
    db.runs[rid]["pending_interrupt"] = {
        "type": "cap_hit",
        "reason": "global",
        "resets_at": past_reset.isoformat(),
        "options": ["report_now", "wait"],
    }

    paused = await respond(
        db,  # type: ignore[arg-type]
        run_uuid=rid,
        user_uuid="u1",
        payload={"action": "wait"},
    )
    assert paused["status"] == "paused"
    assert paused["resume_after"] == past_reset.isoformat()
    assert db.jobs == []  # wait does not immediately enqueue before reset

    # Scheduler tick finds the due paused run and enqueues with exact idempotency key.
    queued = await requeue_due_paused_runs(db)  # type: ignore[arg-type]
    assert queued == 1
    assert len(db.jobs) == 1
    job = db.jobs[0]
    assert job["type"] == "research"
    assert job["payload"] == {"run_uuid": rid, "resume": {"action": "wait"}}
    assert job["idempotency_key"] == f"research-resume:{rid}:{past_reset.isoformat()}"


@pytest.mark.asyncio
async def test_advance_run_meters_global_for_managed_only_and_preloads_manifest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from langchain_core.messages import AIMessage, HumanMessage

    from src.kc.core import models as models_mod
    from tests.unit.fakes import ScriptedChatModel

    # 1. Verify ainvoke_metered(..., session=None, meter_standalone=True) calls consume_global_resource(None, ...).
    consumed: list[tuple[Any, str]] = []

    async def fake_consume(session: Any, *, kind: str, **kwargs: Any) -> None:
        consumed.append((session, kind))

    monkeypatch.setattr(models_mod, "consume_global_resource", fake_consume)
    model = ScriptedChatModel(responses=[AIMessage(content="ok"), AIMessage(content="ok2")])
    await models_mod.ainvoke_metered(model, [HumanMessage(content="a")], session=None, meter_standalone=False)
    assert consumed == []
    await models_mod.ainvoke_metered(model, [HumanMessage(content="b")], session=None, meter_standalone=True)
    assert consumed == [(None, "llm_call")]

    # 2. Verify advance_run sets meter_global=True for managed runs, False for BYOK, and preloads workspace_manifest.
    db = _FakeResearchDB()
    _patch_common(monkeypatch, db)
    captured_contexts: list[Any] = []

    class _FakeCheckpointer:
        async def aget_tuple(self, cfg: Any) -> None:
            return None

    class _CapturingGraph:
        async def ainvoke(self, inp: Any, *, config: Any, context: Any) -> dict[str, Any]:
            captured_contexts.append(context)
            return {"report": {"title": "Done"}, "stop_reason": "satisfied"}

    async def fake_cp() -> _FakeCheckpointer:
        return _FakeCheckpointer()

    async def fake_tier_map(session: Any, *, user_uuid: str, set_name: str) -> dict[str, str]:
        return {"light": "L", "medium": "M", "reasoning": "R"}

    async def fake_manifest(session: Any, **kwargs: Any) -> str:
        assert session is db
        return "Project: CosmoGraph\nAccessible files: 1"

    monkeypatch.setattr(research_svc, "get_checkpointer", fake_cp)
    monkeypatch.setattr(research_svc, "build_research_graph", lambda cp: _CapturingGraph())
    monkeypatch.setattr(research_svc, "load_user_tier_map", fake_tier_map)
    monkeypatch.setattr(research_svc, "build_workspace_manifest", fake_manifest)

    managed = await create_run(
        db,  # type: ignore[arg-type]
        project_uuid="p1",
        user_uuid="u1",
        convo_uuid="c1",
        question="Managed question",
        model_set="nvidia",
        mode="managed",
        web_enabled=False,
        excluded_docs=[],
        dispatch=False,
    )
    byok = await create_run(
        db,  # type: ignore[arg-type]
        project_uuid="p1",
        user_uuid="u1",
        convo_uuid="c1",
        question="BYOK question",
        model_set="nvidia",
        mode="byok",
        web_enabled=False,
        excluded_docs=[],
        byok_api_key="sk-or-test-key",
        dispatch=False,
    )

    await advance_run(managed["run_uuid"], resume=None, keys={})
    await advance_run(byok["run_uuid"], resume=None, keys={"byok_api_key": "sk-or-test-key"})

    assert len(captured_contexts) == 2
    assert captured_contexts[0].meter_global is True
    assert captured_contexts[0].workspace_manifest == "Project: CosmoGraph\nAccessible files: 1"
    assert captured_contexts[1].meter_global is False
    assert captured_contexts[1].workspace_manifest == "Project: CosmoGraph\nAccessible files: 1"


@pytest.mark.asyncio
async def test_advance_run_reaped_job_after_mid_wave_crash_resumes_with_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When jobs.reap() retries an approve job after a mid-wave crash, pass None instead of stale Command(resume=...)."""
    from types import SimpleNamespace

    db = _FakeResearchDB()
    _patch_common(monkeypatch, db)
    received_inputs: list[Any] = []

    class _FakeCheckpointer:
        async def aget_tuple(self, cfg: Any) -> Any:
            return object()

    class _RecordingGraph:
        async def aget_state(self, cfg: Any) -> Any:
            return SimpleNamespace(next=("subagent",), interrupts=())

        async def ainvoke(self, inp: Any, *, config: Any, context: Any) -> dict[str, Any]:
            received_inputs.append(inp)
            return {"report": {"title": "Recovered"}, "stop_reason": "satisfied"}

    async def fake_cp() -> _FakeCheckpointer:
        return _FakeCheckpointer()

    async def fake_tier_map(session: Any, *, user_uuid: str, set_name: str) -> dict[str, str]:
        return {"light": "L", "medium": "M", "reasoning": "R"}

    monkeypatch.setattr(research_svc, "get_checkpointer", fake_cp)
    monkeypatch.setattr(research_svc, "build_research_graph", lambda cp: _RecordingGraph())
    monkeypatch.setattr(research_svc, "load_user_tier_map", fake_tier_map)

    run = await create_run(
        db,  # type: ignore[arg-type]
        project_uuid="p1",
        user_uuid="u1",
        convo_uuid="c1",
        question="Mid-wave crash recovery",
        model_set="nvidia",
        mode="managed",
        web_enabled=False,
        excluded_docs=[],
        dispatch=False,
    )
    rid = run["run_uuid"]
    db.runs[rid]["approved_at"] = datetime.now(UTC)
    db.runs[rid]["status"] = "running"

    await advance_run(rid, resume={"action": "approve"}, keys={})

    assert received_inputs == [None]
    assert db.runs[rid]["status"] == "completed"


async def test_advance_run_never_revives_a_run_stopped_mid_graph(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stop while the graph is running: the worker's final update must leave the run cancelled."""
    db = _FakeResearchDB()
    _patch_common(monkeypatch, db)
    holder: dict[str, str] = {}

    class _FakeCheckpointer:
        async def aget_tuple(self, cfg: Any) -> Any:
            return object()

    class _StoppedMidRunGraph:
        async def ainvoke(self, inp: Any, *, config: Any, context: Any) -> dict[str, Any]:
            db.runs[holder["rid"]]["status"] = "cancelled"  # user's Stop lands mid-run
            return {"report": {"title": "Late"}, "stop_reason": "satisfied"}

    async def fake_cp() -> _FakeCheckpointer:
        return _FakeCheckpointer()

    async def fake_tier_map(session: Any, *, user_uuid: str, set_name: str) -> dict[str, str]:
        return {"light": "L", "medium": "M", "reasoning": "R"}

    monkeypatch.setattr(research_svc, "get_checkpointer", fake_cp)
    monkeypatch.setattr(research_svc, "build_research_graph", lambda cp: _StoppedMidRunGraph())
    monkeypatch.setattr(research_svc, "load_user_tier_map", fake_tier_map)

    run = await create_run(
        db,  # type: ignore[arg-type]
        project_uuid="p1",
        user_uuid="u1",
        convo_uuid="c1",
        question="Stopped mid-run",
        model_set="nvidia",
        mode="managed",
        web_enabled=False,
        excluded_docs=[],
        dispatch=False,
    )
    holder["rid"] = run["run_uuid"]
    db.runs[run["run_uuid"]]["approved_at"] = datetime.now(UTC)
    db.runs[run["run_uuid"]]["status"] = "running"

    await advance_run(run["run_uuid"], resume=None, keys={})

    assert db.runs[run["run_uuid"]]["status"] == "cancelled"
    assert db.runs[run["run_uuid"]]["report"] is None


@pytest.mark.asyncio
async def test_cap_hit_wait_emits_event_on_caller_session_without_nested_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """respond(action='wait') must emit run_paused_for_reset on the caller's session to avoid Postgres FK deadlock."""
    db = _FakeResearchDB()
    real_emit = events_mod.emit
    _patch_common(monkeypatch, db)
    # Restore real emit and forbid opening any nested SessionLocal inside events.emit.
    monkeypatch.setattr(events_mod, "emit", real_emit)

    def _forbid_nested_session() -> Any:
        raise AssertionError("events.emit must not open a second SessionLocal while holding research_runs lock")

    monkeypatch.setattr(events_mod, "SessionLocal", _forbid_nested_session)

    run = await create_run(
        db,  # type: ignore[arg-type]
        project_uuid="p1",
        user_uuid="u1",
        convo_uuid="c1",
        question="Cap wait deadlock guard",
        model_set="nvidia",
        mode="managed",
        web_enabled=False,
        excluded_docs=[],
        dispatch=False,
    )
    rid = run["run_uuid"]
    reset_at = (datetime.now(UTC) + timedelta(hours=2)).replace(microsecond=0).isoformat()
    db.runs[rid]["status"] = "awaiting_input"
    db.runs[rid]["pending_interrupt"] = {
        "type": "cap_hit",
        "reason": "global",
        "resets_at": reset_at,
        "options": ["report_now", "wait"],
    }
    commits_before = db.committed

    paused = await respond(
        db,  # type: ignore[arg-type]
        run_uuid=rid,
        user_uuid="u1",
        payload={"action": "wait"},
    )
    assert paused["status"] == "paused"
    assert paused["resume_after"] == reset_at
    assert db.committed == commits_before  # caller controls transaction commit
    assert db.events == [
        {
            "run_uuid": rid,
            "kind": "run_paused_for_reset",
            "payload": {"resets_at": reset_at},
        }
    ]


@pytest.mark.asyncio
async def test_respond_clarify_persists_and_returns_clarification_pairs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _FakeResearchDB()
    _patch_common(monkeypatch, db)

    run = await create_run(
        db,  # type: ignore[arg-type]
        project_uuid="p1",
        user_uuid="u1",
        convo_uuid="c1",
        question="Generate SRS for ProofPath",
        model_set="nvidia",
        mode="managed",
        web_enabled=False,
        excluded_docs=[],
        dispatch=False,
    )
    rid = run["run_uuid"]
    db.runs[rid]["status"] = "awaiting_input"
    db.runs[rid]["pending_interrupt"] = {
        "type": "clarify",
        "questions": [
            "Which IEEE standard should the SRS follow?",
            "Should deployment diagrams be included?",
        ],
    }

    updated = await respond(
        db,  # type: ignore[arg-type]
        run_uuid=rid,
        user_uuid="u1",
        payload={"answers": ["IEEE 830 and 29148", ""]},
        dispatch=False,
    )
    assert updated["status"] == "drafting"
    assert updated["pending_interrupt"] is None
    assert updated["clarifications"] == [
        {
            "question": "Which IEEE standard should the SRS follow?",
            "answer": "IEEE 830 and 29148",
        }
    ]
