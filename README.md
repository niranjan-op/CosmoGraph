<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/logo-wordmark-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="assets/logo-wordmark-light.svg" />
  <img alt="CosmoGraph" src="assets/logo-wordmark-light.svg" height="52" />
</picture>

CosmoGraph is a shared workspace for small software teams to query project docs with page citations, maintain a human-approved decision graph, sketch flows on Excalidraw, and export a Markdown vault for coding agents.

Live app: https://the-brain-plum.vercel.app/

![How CosmoGraph works](assets/how-it-works.svg)

## Why a GUI between you and the model

In his talk *Software Is Changing (Again)*, Andrej Karpathy describes partial-autonomy apps: a dedicated GUI sits between the human and the LLM, with an autonomy slider so you decide how much work to hand off. Full agent autonomy over project specs is hard to audit because you cannot tell what the model read or changed. CosmoGraph keeps the agent on a shorter leash and puts the human in charge of context and graph writes.

![The GUI between human and model](assets/human-autonomy-gui.svg)

| Surface | What you control | What the model does |
| --- | --- | --- |
| Scoped chat | Tick or untick files per thread, rewind turns, pick model tier, share or keep private | Reads checked docs only; streams SSE answers with page and paragraph citations |
| Decision graph | Inspect nodes in 2D/3D, run impact checks and lint, approve or reject every write | Extracts candidate decisions and flags conflicts on upload; never writes on its own |
| Discovery Canvas | Edit Excalidraw shapes directly and decide what promotes to the graph | Co-sketches flows in chat and lays out diagrams with ELK |
| Deep Research | Set wave, step, search, and daily USD caps; stop or resume runs | Runs parallel LangGraph subagents with Postgres checkpoints |

## Coding-agent vault round-trip

Export any project as a versioned `kc.vault.v1` zip and drop it into a repo so coding agents read your agreed decisions and diagrams directly, or re-import `vault.json` into another workspace.

![Project State Vault round-trip](assets/vault-loop.svg)

## Stack

| Layer | Implementation |
| --- | --- |
| API & workers | Python 3.13, FastAPI, SQLAlchemy (`asyncpg` / `psycopg`), Alembic, LangGraph |
| Database | PostgreSQL 17 with `pgvector` and `pg_textsearch` (`tsvector` fallback, optional Neo4j AuraDB mirror) |
| Embeddings & parsing | Local INT8 ONNX `BAAI/bge-base-en-v1.5` (no PyTorch), `pdfplumber`, `pypdfium2`, optional LlamaParse and Reducto |
| Storage & auth | MinIO (S3 API) locally or native GCS on Cloud Run; Firebase Auth (emulator locally) |
| Frontend | React 19, TypeScript, Vite 8, Tailwind CSS 4, Excalidraw, `elkjs`, `d3-force-3d`, Mermaid, Shiki |

## Quick start

Requires Python 3.13+, [uv](https://docs.astral.sh/uv/), Node 22+, and Docker.

```bash
# 1. Configure .env (set POSTGRES_*, S3_*, and OPENROUTER_API_KEY or GEMINI_API_KEY)
cp .env.example .env

# 2. Boot Postgres (5433), Firebase Auth Emulator (9099), and MinIO (9000)
docker compose up -d

# 3. Install backend deps, migrate DB, and start the API (8000)
uv sync
uv run alembic upgrade head
uv run uvicorn main:app --reload

# 4. In a second terminal, start the web client (5173)
cd frontend && npm install && npm run dev
```

`RUN_LOCAL_WORKERS=true` runs ingestion and graph jobs inside the API process. To run the worker standalone, set `RUN_LOCAL_WORKERS=false` and run `uv run python -m src.kc.worker --daemon`. Use `npm run share` in `frontend/` to proxy API and auth emulator traffic through one origin behind a tunnel.

<details>
<summary>Repository layout</summary>

```text
main.py                    FastAPI entrypoint and HTTP/SSE routes
src/kc/core/               Config, database, auth, storage, LLM client, rate limits
src/kc/modules/
  artifacts/               Versioned project artifacts (ADRs, plans, reports)
  canvas/                  Discovery Canvas boards, dossier, ELK sync, visual review
  chat/                    RAG agent, citations, compaction, streaming turns, BYOK
  exports/                 Markdown, DOCX, PDF, and TXT renderers
  graph/                   Proposals, conflict checks, Postgres/Aura reads, gardening
  ingestion/               Tiered PDF/file parsers, chunker, image description, ONNX embedder
  research/                LangGraph multi-wave deep research and Postgres checkpointer
  search/                  Vector, BM25/tsvector, and hybrid RRF retrieval
  sharing/                 Project RBAC (up to 4 members), invite links, Resend/SMTP
  usage/                   Daily quotas, USD circuit breaker, parser credit tracking
  vault/                   Project State Vault zip exporter and importer
  websearch/               OpenRouter, Vertex grounded, and user-key SerpApi search
src/kc/worker/             Background job worker (drain-and-exit or --daemon mode)
migrations/                Alembic migrations (see db_schema.md)
frontend/                  Vite + React web client
docker/                    Custom Postgres 17 image and Firebase emulator config
deploy/                    Google Cloud Shell deployment script
tests/                     Unit, integration, and retrieval eval suites
```

</details>

<details>
<summary>Configuration notes</summary>

- Docker maps Postgres to `127.0.0.1:5433` so it does not clash with a local Postgres on `5432`.
- `NEO4J_ENABLED` is `false` by default; Postgres handles graph storage and reads without AuraDB.
- Set `KEYWORD_ENGINE=tsvector` if your Postgres host does not ship `pg_textsearch`.
- Daily budget caps live under `ENFORCE_GLOBAL_DAILY_LIMITS` and `GLOBAL_DAILY_*` in `.env.example`. User BYOK LLM and SerpApi keys stay request-scoped.
- `Dockerfile` pre-caches the ~110 MB ONNX embedder at build time (`HF_HUB_OFFLINE=1` at runtime); locally it downloads once on first run.

</details>

## Tests and deployment

```bash
uv run pytest && uv run ruff check . && uv run pyright
cd frontend && npm run lint && npm run build
```

Production runs the backend container ([Dockerfile](Dockerfile)) on Cloud Run + Cloud SQL + GCS and the frontend on Vercel or Firebase Hosting. See [deploy/gcp_cloud_shell_deploy.sh](deploy/gcp_cloud_shell_deploy.sh), [CLOUDSQL_IMPLEMENTATION_GUIDE.md](CLOUDSQL_IMPLEMENTATION_GUIDE.md), [PORTABILITY_GUIDE.md](PORTABILITY_GUIDE.md), and [db_schema.md](db_schema.md).

## License

MIT. See [LICENSE](LICENSE).
