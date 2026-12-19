from typing import Literal

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import SettingsConfigDict

from src.kc.core.dbconfig import DbSettings


class Settings(DbSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    db_pool_size: int = 12
    db_max_overflow: int = 12
    db_pool_pre_ping: bool = False

    firebase_project_id: str
    firebase_auth_emulator_host: str | None = None
    allow_dev_auth_tokens: bool = False

    # S3 API: MinIO locally, Supabase/Oracle later. On GCS with no keys set, storage.py uses the
    # native client with the runtime service account (orgs often block HMAC/SA key creation).
    storage_backend: Literal["s3", "gcs", "local"] | None = None
    s3_endpoint: str
    s3_access_key: str = Field(
        default="",
        validation_alias=AliasChoices("s3_access_key", "s3_access_key_id"),
    )
    s3_secret_key: str = Field(
        default="",
        validation_alias=AliasChoices("s3_secret_key", "s3_secret_access_key"),
    )
    s3_bucket: str
    s3_region: str = "us-east-1"

    keyword_engine: Literal["bm25", "tsvector"] = "bm25"
    query_rate_limit_per_minute: int = 10

    # Quotas & Deep Research defaults (D018, D020, D021)
    user_daily_llm_calls: int = 50
    project_default_daily_llm_calls: int = 150
    global_daily_llm_calls: int = 500
    user_daily_uploads: int = 10
    project_default_daily_uploads: int = 25
    global_daily_uploads: int = 50
    global_daily_upload_mb: int = 200
    user_daily_web_searches: int = 15
    global_daily_web_searches: int = 150
    global_daily_worker_runs: int = 100
    global_daily_worker_seconds: int = 3600
    global_daily_api_requests: int = 50000
    global_daily_exports: int = 100

    # App-wide daily USD spend cap & conservative per-service unit cost estimates
    enforce_global_daily_limits: bool = True
    global_daily_budget_usd: float = 6.00
    global_daily_fixed_infra_usd: float = 2.50
    llm_input_usd_per_1m_tokens: float = 0.25
    llm_output_usd_per_1m_tokens: float = 1.50
    llm_min_cost_per_call_usd: float = 0.004
    cost_per_upload_usd: float = 0.015
    cost_per_web_search_usd: float = 0.005
    cost_per_worker_second_usd: float = 0.000088
    cost_per_api_request_usd: float = 0.0001
    cost_per_export_usd: float = 0.002

    # Deep-research v2 caps (Plan 2)
    research_max_tasks: int = 8
    research_max_waves: int = 3
    research_max_repair_rounds: int = 2
    research_max_dependency_depth: int = 3
    research_max_tool_calls_per_task: int = 8
    research_max_llm_calls_per_run: int = 80
    # None -> callers fall back to llm_max_concurrency
    research_max_parallel_subagents: int | None = None
    research_min_new_findings_per_wave: int = 1
    research_plan_drafts_per_day: int = 3
    research_monthly_runs: int = 1
    research_max_active_runs_per_user: int = 1
    research_checkpoint_pool_size: int = 4
    artifact_tier: Literal["light", "medium", "reasoning"] = "medium"
    max_file_size_mb: int = 5
    max_figures_per_doc: int = 20
    pdf_max_rendered_pages: int = 25
    web_search_grounding_model: str = "gemini-2.5-flash"
    # OpenRouter built-in web search (`openrouter:web_search` server tool).
    # Opt-in for Managed mode (billed to OPENROUTER_API_KEY credits); BYOK OpenRouter users get it automatically.
    openrouter_web_search_enabled: bool = False
    openrouter_web_search_model: str = "nvidia/nemotron-3.5-lightning:free"
    openrouter_web_search_engine: Literal["auto", "exa", "parallel", "perplexity", "native"] = "auto"
    openrouter_web_search_max_results: int = 5
    # OpenRouter :free limits (verified 2026-12-02): 20 req/min globally per account;
    # 50 req/day (<$10 lifetime credits) or 1,000 req/day (>=$10 lifetime credits), resetting 00:00 UTC.
    llm_max_concurrency: int = 8

    # Model sets & tiers (D029): Vertex AI / Gemini models temporarily removed until Vertex AI is configured.
    model_sets: dict[str, dict[str, str]] = Field(
        default_factory=lambda: {
            "nvidia": {
                "light": "nvidia/nemotron-3.5-lightning:free",
                "medium": "nvidia/nemotron-3.5-super-vl:free",
                "reasoning": "nvidia/nemotron-3-ultra-550b-a55b:free",
                "vision": "nvidia/nemotron-3.5-super-vl:free",
            },
        }
    )

    # Extra model ids users may remap onto tiers, per set name (beyond `model_sets`)
    model_catalog_extra: dict[str, list[str]] = Field(default_factory=dict)

    # LLM & Local Embeddings
    gemini_api_key: str | None = None
    google_api_key: str | None = None
    vertex_api_key: str | None = None
    google_genai_use_vertexai: bool = False
    google_cloud_project: str | None = None
    google_cloud_location: str | None = None
    image_model: str = "nvidia/nemotron-3.5-super-vl:free"
    embed_model: str = "BAAI/bge-base-en-v1.5"
    embed_onnx_repo: str = "Qdrant/bge-base-en-v1.5-onnx-Q"
    embed_onnx_filename: str = "model_optimized.onnx"
    embed_onnx_threads: int = 4
    chat_model: str = "nvidia/nemotron-3.5-lightning:free"

    # Tiered PDF parsing cascade: Smart-Skip (local) -> LlamaParse -> Reducto -> Local + Vision LLM
    pdf_smart_skip_enabled: bool = True
    llamaparse_api_key: str | None = None
    llamaparse_base_url: str = "https://api.cloud.llamaindex.ai"
    llamaparse_api_version: str = "2026-03-01"
    llamaparse_tier: Literal["fast", "cost_effective", "agentic", "agentic_plus"] = "cost_effective"
    llamaparse_global_monthly_credits: int = 10000
    llamaparse_user_monthly_credits: int = 400
    reducto_api_key: str | None = None
    reducto_base_url: str = "https://platform.reducto.ai"
    reducto_model: Literal["r-1", "r-1-mini"] = "r-1"
    reducto_global_budget_usd: float = 150.0
    reducto_user_budget_usd: float = 6.0
    # Output cap for the chat agent's final answer (thinking + answer on Gemini; completion on OpenRouter).
    chat_max_output_tokens: int = 40000
    # Chat Window Limits & Rolling Compaction
    chat_max_query_chars: int = 8000
    chat_max_messages_per_conversation: int = 200
    chat_recent_history_messages: int = 6
    chat_compact_trigger_messages: int = 12
    chat_compact_trigger_chars: int = 12000
    chat_summary_max_chars: int = 3500
    # Discovery Canvas Board Limits
    canvas_max_boards_per_session: int = 15
    canvas_max_boards_per_project: int = 45
    canvas_max_batch_create_boards: int = 3
    # Per-turn agent tool caps (D029 §6.2)
    agent_tool_limits: dict[str, int] = Field(
        default_factory=lambda: {
            "search": 4,
            "graph": 4,
            "web_search": 3,
            "web_fetch": 3,
            "create_document": 1,
            "propose_graph_update": 2,
        }
    )
    agent_max_tool_calls_per_turn: int = 8
    # Serverless background graph gardening (D033)
    garden_dry_run: bool = False
    garden_max_llm_calls_per_sweep: int = 6
    garden_duplicate_cosine_threshold: float = 0.90
    garden_cron_secret: str | None = None
    # Optional directory holding DejaVuSans*.ttf + DejaVuSansMono.ttf for Unicode PDF exports.
    export_pdf_font_dir: str | None = None
    openrouter_api_key: str | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    # Neo4j AuraDB (Graph projection from Postgres source-of-truth; disabled by default until NEO4J_ENABLED=true)
    neo4j_enabled: bool = False
    neo4j_uri: str | None = None
    neo4j_username: str | None = None
    neo4j_password: str | None = None
    neo4j_database: str = "neo4j"
    graph_read_backend: Literal["auto", "neo4j", "aura", "postgres"] = "auto"

    # Workers
    run_local_workers: bool = False
    run_ingest_workers_in_api: bool = False
    worker_concurrency: int = 1
    ingest_worker_concurrency: int = 2
    worker_lease_seconds: int = 180
    # How often a running job renews its lease and checks `cancel_requested` (also the Stop latency).
    worker_heartbeat_seconds: int = 15

    # Dispatch
    queue_dispatcher: Literal["local", "cloudrun", "none"] = "local"
    cloud_run_project: str | None = None   # None -> project from ADC
    cloud_run_region: str | None = None
    cloud_run_job_name: str | None = None

    # Project Sharing & Pluggable Invite Email Pipeline
    app_public_url: str = "http://localhost:5173"
    invite_ttl_days: int = 7
    invite_email_provider: Literal["none", "resend", "smtp"] = "none"
    invite_email_from: str = "CosmoGraph <noreply@cosmograph.local>"
    resend_api_key: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_use_tls: bool = True

    @model_validator(mode="after")
    def _check_dispatch(self):
        if self.queue_dispatcher == "cloudrun" and not (self.cloud_run_region and self.cloud_run_job_name):
            raise ValueError("QUEUE_DISPATCHER=cloudrun needs CLOUD_RUN_REGION and CLOUD_RUN_JOB_NAME")
        if self.run_local_workers and self.queue_dispatcher == "cloudrun":
            raise ValueError("RUN_LOCAL_WORKERS must be off when QUEUE_DISPATCHER=cloudrun")
        return self


settings = Settings()  # pyright: ignore[reportCallIssue]  # fields come from env
