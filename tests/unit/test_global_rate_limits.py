"""Tests for app-wide $6.00/day budget, service rate limits, graceful shutdown, and UTC reset."""
from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

from src.kc.core import llm, openrouter
from src.kc.core.config import settings
from src.kc.modules.artifacts import service as artifacts_svc
from src.kc.modules.chat import agent
from src.kc.modules.graph import conflicts, extractor, proposals
from src.kc.modules.ingestion import images
from src.kc.modules.usage import budget
from src.kc.worker import runner


class FakeResult:
    def __init__(self, *, one=None, one_or_none=None, mapping=None, mappings_list=None):
        self._one = one
        self._one_or_none = one_or_none
        self._mapping = mapping
        self._mappings_list = mappings_list or []

    def scalar_one(self):
        return self._one

    def scalar_one_or_none(self):
        return self._one_or_none

    def mappings(self):
        return self

    def first(self):
        return self._mapping

    def one(self):
        return self._mapping

    def all(self):
        return self._mappings_list


class FakeBudgetSession:
    """In-memory AsyncSession supporting `usage`, `usage_events`, and `daily_circuit_breaker`."""

    def __init__(self) -> None:
        self.usage_rows: dict[tuple[str, str, str, object], int] = {}
        self.events: dict[str, dict] = {}
        self.breaker: dict[object, dict] = {}
        self.project_daily_llm = 500
        self.project_daily_uploads = 500

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    @asynccontextmanager
    async def begin_nested(self):
        snap = dict(self.usage_rows)
        try:
            yield self
        except Exception:
            self.usage_rows = snap
            raise

    async def commit(self):
        pass

    async def rollback(self):
        pass

    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        p = params or {}
        today = budget.utc_today()

        if "SELECT daily_llm_calls FROM projects" in sql:
            return FakeResult(one_or_none=self.project_daily_llm)
        if "SELECT daily_uploads FROM projects" in sql:
            return FakeResult(one_or_none=self.project_daily_uploads)

        if "INSERT INTO daily_circuit_breaker" in sql:
            day = p.get("day", today)
            existing = self.breaker.get(day)
            self.breaker[day] = {
                "tripped": True,
                "reason_code": (existing or {}).get("reason_code") or p.get("rc"),
                "reason_detail": (existing or {}).get("reason_detail") or p.get("rd"),
            }
            return FakeResult()

        if "SELECT tripped, reason_code, reason_detail FROM daily_circuit_breaker" in sql:
            day = p.get("day", today)
            return FakeResult(mapping=self.breaker.get(day))

        if "SELECT kind, used FROM usage" in sql:
            day = p.get("day", today)
            rows = [
                {"kind": k, "used": v}
                for (st, sid, k, d), v in self.usage_rows.items()
                if st == "global" and sid == "global" and d == day
            ]
            return FakeResult(mappings_list=rows)

        if "INSERT INTO usage (scope_type, scope_id" in sql:
            day = p.get("day", today)
            key = (str(p["st"]), str(p["sid"]), str(p["kind"]), day)
            cur = self.usage_rows.get(key, 0)
            amt = int(p["amt"])
            cap = int(p["cap"])
            if cur + amt <= cap:
                self.usage_rows[key] = cur + amt
                return FakeResult(one_or_none=cur + amt)
            return FakeResult(one_or_none=None)

        if "INSERT INTO usage (day, scope_type, scope_id" in sql:
            day = p.get("day", today)
            key = ("global", "global", "spend_micros", day)
            self.usage_rows[key] = self.usage_rows.get(key, 0) + int(p["amt"])
            return FakeResult(one_or_none=self.usage_rows[key])

        if "SELECT coalesce( (SELECT used FROM usage" in sql:
            day = p.get("day", today)
            key = (str(p["st"]), str(p["sid"]), str(p["kind"]), day)
            return FakeResult(one=self.usage_rows.get(key, 0))

        if "INSERT INTO usage_events" in sql:
            ev_id = str(uuid.uuid4())
            self.events[ev_id] = {
                "event_uuid": ev_id,
                "user_uuid": str(p["u"]),
                "project_uuid": p.get("p"),
                "kind": str(p["kind"]),
                "amount": int(p["amt"]),
                "day": today,
                "refunded": False,
            }
            return FakeResult(one=ev_id)

        return FakeResult()


@pytest.fixture(autouse=True)
def _isolated_budget(monkeypatch):
    budget.reset_circuit_breaker_cache()
    db = FakeBudgetSession()
    monkeypatch.setattr(budget, "SessionLocal", lambda: db)
    monkeypatch.setattr(settings, "enforce_global_daily_limits", True)
    monkeypatch.setattr(settings, "global_daily_budget_usd", 6.00)
    monkeypatch.setattr(settings, "global_daily_fixed_infra_usd", 2.50)
    yield db
    budget.reset_circuit_breaker_cache()


def test_variable_budget_accounts_for_fixed_infra_reserve():
    assert budget.variable_budget_micros() == 3_500_000
    assert budget.estimate_llm_cost_micros(0, 0) == budget.usd_to_micros(settings.llm_min_cost_per_call_usd)
    # 1M input ($0.25) + 1M output ($1.50) = $1.75
    assert budget.estimate_llm_cost_micros(1_000_000, 1_000_000) == 1_750_000


async def test_daily_usd_budget_trips_and_blocks_all_services(monkeypatch, _isolated_budget):
    monkeypatch.setattr(settings, "global_daily_budget_usd", 2.51)
    monkeypatch.setattr(settings, "global_daily_fixed_infra_usd", 2.50)
    assert budget.variable_budget_micros() == 10_000  # $0.01 variable cap

    # Two uploads ($0.015 each) cannot both fit in $0.01 -> first trips immediately
    with pytest.raises(budget.AppShutdownError) as exc_info:
        await budget.consume_global_resource(
            _isolated_budget,
            kind="doc_upload",
            amount=1,
            cap=50,
            cost_micros=budget.usd_to_micros(0.015),
        )
    assert exc_info.value.reason_code == "DAILY_BUDGET_EXCEEDED"
    assert exc_info.value.to_dict()["code"] == "APP_DAILY_LIMIT_REACHED"

    status = await budget.get_circuit_breaker_status(session=_isolated_budget, bypass_cache=True)
    assert status["shutdown"] is True
    assert status["status"] == "shutdown"


async def test_post_call_token_reconciliation_trips_on_heavy_output(monkeypatch, _isolated_budget):
    monkeypatch.setattr(settings, "global_daily_budget_usd", 2.55)
    monkeypatch.setattr(settings, "global_daily_fixed_infra_usd", 2.50)
    # 100k output tokens at $1.50/1M = $0.15 > $0.05 remaining variable budget
    reserved = await budget.reserve_managed_llm_call(_isolated_budget)
    assert reserved == budget.usd_to_micros(settings.llm_min_cost_per_call_usd)

    await budget.reconcile_llm_token_cost(
        _isolated_budget,
        input_tokens=10_000,
        output_tokens=100_000,
        reserved_micros=reserved,
    )

    with pytest.raises(budget.AppShutdownError):
        budget.assert_not_shutdown_sync()


@pytest.mark.parametrize(
    ("kind", "setting_attr", "cap_val"),
    [
        ("llm_call", "global_daily_llm_calls", 1),
        ("doc_upload", "global_daily_uploads", 1),
        ("upload_bytes", "global_daily_upload_mb", 1),
        ("web_search", "global_daily_web_searches", 1),
        ("worker_run", "global_daily_worker_runs", 1),
        ("worker_seconds", "global_daily_worker_seconds", 1),
        ("api_request", "global_daily_api_requests", 1),
        ("doc_export", "global_daily_exports", 1),
    ],
)
async def test_each_paid_service_cap_trips_global_shutdown(kind, setting_attr, cap_val, monkeypatch, _isolated_budget):
    monkeypatch.setattr(settings, setting_attr, cap_val)
    cap = cap_val * 1024 * 1024 if kind == "upload_bytes" else cap_val
    await budget.consume_global_resource(_isolated_budget, kind=kind, amount=cap, cap=cap, cost_micros=0)

    with pytest.raises(budget.AppShutdownError) as exc_info:
        await budget.consume_global_resource(_isolated_budget, kind=kind, amount=1, cap=cap, cost_micros=0)
    assert exc_info.value.reason_code == f"GLOBAL_{kind.upper()}_LIMIT_EXCEEDED"


async def test_fastapi_locks_down_all_routes_except_health_and_status(monkeypatch):
    import main
    from src.kc.core.auth import get_current_user
    from src.kc.core.db import get_session

    user_id = str(uuid.uuid4())
    proj_id = str(uuid.uuid4())
    convo_id = str(uuid.uuid4())

    class DummySession:
        async def commit(self):
            pass

        async def rollback(self):
            pass

        async def execute(self, *a, **kw):
            return FakeResult()

    async def override_user():
        return {"user_uuid": user_id, "email": "u@example.com", "display_name": "U"}

    async def override_sess():
        yield DummySession()

    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_sess
    try:
        await budget.trip_circuit_breaker("DAILY_BUDGET_EXCEEDED", "Daily $6.00 limit reached")

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as ac:
            health = await ac.get("/healthz")
            assert health.status_code == 200

            sys_status = await ac.get("/system/status")
            assert sys_status.status_code == 200
            status_body = sys_status.json()
            assert status_body["shutdown"] is True
            assert status_body["status"] == "shutdown"

            cors = await ac.options(
                "/projects",
                headers={
                    "Origin": "http://localhost:5173",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert cors.status_code == 200

            # Every regular app endpoint (including BYOK chat!) must return 503 graceful shutdown
            for method, path, kwargs in [
                ("GET", "/", {}),
                ("GET", "/auth/me", {}),
                ("GET", "/projects", {}),
                ("POST", f"/projects/{proj_id}/conversations/{convo_id}/messages", {"json": {"query": "hi", "mode": "byok"}, "headers": {"X-LLM-Api-Key": "AIza-user-byok-key"}}),
                ("POST", f"/projects/{proj_id}/artifacts", {"json": {"title": "Plan", "mode": "byok"}, "headers": {"X-LLM-Api-Key": "AIza-user-byok-key"}}),
                ("POST", f"/projects/{proj_id}/graph/proposals", {"json": {"convo_uuid": convo_id, "transcript_text": "hello"}}),
                ("POST", f"/projects/{proj_id}/documents/{uuid.uuid4()}/conflicts", {}),
            ]:
                resp = await ac.request(method, path, **kwargs)
                assert resp.status_code == 503, f"Expected 503 for {method} {path}, got {resp.status_code}"
                assert resp.headers.get("X-KC-Shutdown") == "daily-limit"
                assert int(resp.headers["Retry-After"]) >= 1
                assert resp.json()["detail"]["code"] == "APP_DAILY_LIMIT_REACHED"
    finally:
        main.app.dependency_overrides.clear()


async def test_llm_layers_refuse_all_calls_when_shutdown_tripped(monkeypatch):
    await budget.trip_circuit_breaker("DAILY_BUDGET_EXCEEDED", "Daily $6.00 limit reached")
    called = 0

    async def never_called():
        nonlocal called
        called += 1
        return "should-not-run"

    with pytest.raises(budget.AppShutdownError):
        await llm.call_with_retries(never_called)

    or_client = openrouter.OpenRouterClient(api_key="sk-or-test", default_model="test/model")
    with pytest.raises(budget.AppShutdownError):
        await or_client.aio.interactions.create(model="test/model", input="hi")

    monkeypatch.setattr(images, "_build_vision_model", never_called)
    with pytest.raises(budget.AppShutdownError):
        await images.describe_image(b"\x89PNG", "image/png", "diagram.png")

    monkeypatch.setattr(extractor, "_build_extractor_model", never_called)
    with pytest.raises(budget.AppShutdownError):
        await extractor.extract_and_sync_document_graph("p1", "d1", "u1", "doc.md", [{"chunk_id": "c1", "text": "hello"}])

    with pytest.raises(budget.AppShutdownError):
        await proposals.propose_from_conversation(project_uuid="p1", convo_uuid="c1", transcript_text="Decision: use Postgres")

    sess = FakeBudgetSession()
    with pytest.raises(budget.AppShutdownError):
        await artifacts_svc.generate_project_artifact(
            sess,  # type: ignore[arg-type]
            project_uuid="p1",
            user_uuid="u1",
            artifact_type="adr",
            title="Test ADR",
            mode="byok",
            byok_api_key="AIza-byok-test-1234",
        )

    class ConflictStubSession:
        async def execute(self, stmt, params=None):
            sql = str(stmt)
            if "FROM nodes" in sql:
                return FakeResult(mappings_list=[{"node_uuid": "n1", "type": "Decision", "name": "D1", "summary": "S", "text": "T", "status": "agreed"}])
            if "FROM chunks" in sql:
                return FakeResult(mappings_list=[{"chunk_id": "c1", "heading_path": "H", "text": "body"}])
            return FakeResult()

    with pytest.raises(budget.AppShutdownError):
        await conflicts.check_document_conflicts(
            ConflictStubSession(),  # type: ignore[arg-type]
            project_uuid="p1",
            doc_uuid="d1",
        )

    with pytest.raises(budget.AppShutdownError):
        await agent.run_agentic_turn(
            session=sess,  # type: ignore[arg-type]
            project_uuid="p1",
            user_uuid="u1",
            query="hello",
            mode="byok",
            byok_api_key="AIza-byok-test-1234",
        )

    assert called == 0


async def test_worker_exits_without_claiming_when_shutdown_tripped(monkeypatch):
    await budget.trip_circuit_breaker("DAILY_BUDGET_EXCEEDED", "Daily $6.00 limit reached")
    claims = 0

    async def fake_claim(_worker_id: str):
        nonlocal claims
        claims += 1

    monkeypatch.setattr(runner, "claim", fake_claim)
    await runner.run_worker("w-test", exit_when_empty=True)
    assert claims == 0


async def test_worker_requeues_job_when_worker_run_limit_trips(monkeypatch):
    monkeypatch.setattr(settings, "global_daily_worker_runs", 0)
    requeued: list[str] = []
    handled: list[str] = []

    async def fake_claim(_worker_id: str):
        return {"job_id": "job-99", "type": "ingest"}

    async def fake_requeue(job_id: str):
        requeued.append(job_id)

    async def fake_handler(job):
        handled.append(job["job_id"])

    async def _async_noop(*_a, **_kw):
        return None

    monkeypatch.setattr(runner, "claim", fake_claim)
    monkeypatch.setattr(runner, "requeue_without_penalty", fake_requeue)
    monkeypatch.setattr(runner, "complete", _async_noop)
    monkeypatch.setattr(runner, "fail", _async_noop)
    monkeypatch.setitem(runner.HANDLERS, "ingest", fake_handler)

    await runner.run_worker("w-test", exit_when_empty=True)
    assert requeued == ["job-99"]
    assert handled == []


async def test_utc_midnight_rollover_restores_access(monkeypatch):
    day_one = datetime(2026, 11, 29, 23, 59, 0, tzinfo=UTC)
    day_two = day_one + timedelta(minutes=2)

    current_now = [day_one]
    monkeypatch.setattr(budget, "_utc_now", lambda: current_now[0])

    await budget.trip_circuit_breaker("DAILY_BUDGET_EXCEEDED", "Day 1 limit")
    with pytest.raises(budget.AppShutdownError):
        budget.assert_not_shutdown_sync()

    # Roll over to next UTC day -> operational automatically
    current_now[0] = day_two
    budget.assert_not_shutdown_sync()
    status = await budget.get_circuit_breaker_status(bypass_cache=True)
    assert status["shutdown"] is False
    assert status["status"] == "operational"
