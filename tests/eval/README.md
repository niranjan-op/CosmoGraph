# Retrieval-Decision Evaluation Set (D029 §6.3)

Manual benchmark measuring whether the LangGraph simple agent retrieves when a query depends on project files/decisions and skips retrieval on greetings, identity questions, arithmetic, general knowledge, and general writing help.

Not run in CI (`pytest tests/unit` does not collect this directory).

## Fixture Workspace Manifest

All 100 labelled queries in `retrieval_decision.jsonl` (50 `should_retrieve=true`, 50 `should_retrieve=false`) are evaluated against the fictional project **Atlas Billing** with 5 ticked files:

- `architecture.md` (14 pages) — modular monolith architecture, webhook data flows, ledger isolation, latency targets
- `adr-004-postgres-queue.md` (6 pages) — Postgres `SKIP LOCKED` job queue vs Celery/RabbitMQ, retry backoff, retention rules
- `api-spec.yaml` (18 pages) — OpenAPI spec for v1 billing endpoints, auth scopes, idempotency codes, rate limits, payload caps
- `q3-cost-model.csv` (2 pages) — Q3 compute/storage/DB spend projections, active-user assumptions, monthly budget cap
- `auth-migration-notes.md` (9 pages) — cutover plan, security risks, open questions, rollback checklist

## Running the Eval

```bash
.venv/Scripts/python tests/eval/run_retrieval_decision.py --model nvidia/nemotron-3.5-lightning:free
.venv/Scripts/python tests/eval/run_retrieval_decision.py --model nvidia/nemotron-3.5-super-vl:free
```

For Gemini / Vertex:

```bash
.venv/Scripts/python tests/eval/run_retrieval_decision.py --model gemini-3.1-flash-lite
.venv/Scripts/python tests/eval/run_retrieval_decision.py --model gemini-3.8-flash
```

## Recorded Results

| Model | Date | Precision | Recall | Accuracy | Notes |
|:--|:--|:--|:--|:--|:--|
| _Pending live run with configured provider key_ | — | — | — | — | Run once per `light` and `medium` model of the active set and paste numbers here. |
