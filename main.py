import asyncio
import io
import json
import logging
import os
import re
import sys
import uuid
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Any, Literal, NoReturn

logger = logging.getLogger(__name__)

import firebase_admin
import openai
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.auth import get_current_user, get_optional_current_user
from src.kc.core.cache import (
    invalidate_project_cache,
    invalidate_user_cache,
    project_tag,
    read_response_cache,
    user_tag,
)
from src.kc.core.config import settings
from src.kc.core.db import SessionLocal, engine, get_session
from src.kc.core.llm import install_secret_redaction_filter, scrub_secrets
from src.kc.core.models import allowed_models_for_set
from src.kc.core.rate_limit import query_rate_limiter
from src.kc.core.storage import download_file, upload_bytes, upload_file
from src.kc.core.trigger import trigger_worker, trigger_worker_background
from src.kc.modules.artifacts.service import (
    add_artifact_to_knowledge_base,
    artifact_task_registry,
    build_artifact_export,
    delete_project_artifact,
    derive_artifact_title,
    generate_project_artifact,
    get_artifact_detail,
    launch_detached_artifact_job,
    list_project_artifacts,
    normalize_artifact_format,
)
from src.kc.modules.canvas.agent import run_canvas_turn
from src.kc.modules.canvas.graph_sync import (
    delete_project_graph_node,
    update_project_graph_node,
)
from src.kc.modules.canvas.schemas import (
    BatchCreateBoardsRequest,
    CanvasActionRequest,
    CanvasBootstrapRequest,
    CanvasTurnRequest,
    CanvasVisualReviewRequest,
    CreateBoardRequest,
    CreateCanvasSessionRequest,
    CreateCanvasThreadRequest,
    DuplicateBoardRequest,
    RenameCanvasSessionRequest,
    SaveBoardRequest,
    UpdateGraphNodeRequest,
)
from src.kc.modules.canvas.service import (
    CanvasBoardLimitError,
    CanvasRevisionConflictError,
    apply_canvas_action,
    bootstrap_canvas_project,
    create_canvas_session,
    create_canvas_thread,
    delete_canvas_thread,
    get_or_create_canvas_session,
    list_all_canvas_conversations,
    list_boards_dashboard,
    list_canvas_sessions,
    list_canvas_threads,
    rename_canvas_session,
    rewind_canvas_turn,
    save_board_scene,
    strip_internal_canvas_state,
    sync_canvas_session_to_graph,
    sync_project_graph_to_postgres,
)
from src.kc.modules.canvas.service import (
    create_board as create_canvas_board,
)
from src.kc.modules.canvas.service import (
    create_boards_batch as create_canvas_boards_batch,
)
from src.kc.modules.canvas.service import (
    delete_board as delete_canvas_board,
)
from src.kc.modules.canvas.service import (
    duplicate_board as duplicate_canvas_board,
)
from src.kc.modules.canvas.service import (
    get_board_detail as get_canvas_board_detail,
)
from src.kc.modules.canvas.thumbnails import resolve_starter_template
from src.kc.modules.canvas.visual_review import review_and_repair_canvas_board
from src.kc.modules.chat.agent import (
    _finalize_ai_message,
    _insert_turn_messages,
    run_agentic_turn,
)
from src.kc.modules.chat.byok import BYOKConfigurationError
from src.kc.modules.chat.citations import format_page_paragraph_label
from src.kc.modules.chat.compaction import (
    ConversationWindowFullError,
    assert_conversation_within_window_limit,
    compact_conversation,
)
from src.kc.modules.chat.conversations import (
    compute_source_scope,
    create_conversation,
    delete_conversation,
    get_accessible_conversation,
    get_conversation_detail,
    list_conversations,
    rewind_conversation_messages,
    set_conversation_excluded_sources,
    update_conversation,
)
from src.kc.modules.chat.project_summary import (
    enqueue_project_summary_refresh,
    get_project_summary,
)
from src.kc.modules.chat.turns import (
    canvas_turn_manager,
    chat_turn_manager,
    post_turn_tasks,
)
from src.kc.modules.exports import (
    MEDIA_TYPES,
    ArtifactExportFormat,
    ExportFormat,
    ExportVariant,
    MessageNotExportableError,
    build_message_export,
    build_research_report_export,
    build_research_report_markdown,
    export_filename,
    render_docx,
    render_pdf,
    render_txt,
)
from src.kc.modules.graph import analytics as graph_analytics
from src.kc.modules.graph.aura import AuraUnavailableError
from src.kc.modules.graph.conflicts import check_document_conflicts
from src.kc.modules.graph.curation import (
    curate_from_upload_conflicts,
    list_pending_proposals,
    resolve_pending_proposal,
)
from src.kc.modules.graph.garden import (
    enqueue_due_garden_jobs,
    get_graph_garden_status,
    run_graph_garden_sweep,
)
from src.kc.modules.graph.gateway import delete_document_cascade
from src.kc.modules.graph.proposals import (
    approve_graph_proposal,
    propose_from_conversation,
)
from src.kc.modules.graph.read_tools import (
    _is_node_allowed,
    invalidate_allowed_nodes_cache,
)
from src.kc.modules.graph.sync import purge_project_from_aura, sync_project_to_aura
from src.kc.modules.ingestion.parsers.parse import (
    BACKGROUND_JOB_TYPES,
    INGEST_JOB_TYPES,
    emit_pg_job_notify,
    enqueue_job,
    list_project_jobs,
    notify_job_enqueued,
    register_lane_wakeup,
    request_job_cancel,
    unregister_lane_wakeup,
)
from src.kc.modules.ingestion.parsers.types import verify_file_size, verify_file_type
from src.kc.modules.research.checkpoint import close_checkpointer
from src.kc.modules.research.events import read_events as read_research_events
from src.kc.modules.research.policy import load_user_tier_map
from src.kc.modules.research.service import (
    InvalidInterruptPayloadError,
    ResearchConflictError,
    ResearchQuotaError,
    create_run,
    detached_research_runner,
)
from src.kc.modules.research.service import (
    get_run as get_research_run,
)
from src.kc.modules.research.service import (
    list_runs as list_research_runs,
)
from src.kc.modules.research.service import (
    respond as respond_research_run,
)
from src.kc.modules.research.service import (
    stop_run as stop_research_run,
)
from src.kc.modules.sharing import (
    ProjectRole,
    SharingError,
    accept_invite,
    create_invite,
    decline_invite,
    get_invite_preview_by_token,
    leave_project,
    list_my_pending_invites,
    list_project_access,
    remove_member,
    require_role,
    resend_invite,
    revoke_invite,
    transfer_ownership,
    update_invite_role,
    update_member_role,
)
from src.kc.modules.usage.budget import (
    AppShutdownError,
    assert_not_shutdown_sync,
    consume_global_resource,
    get_circuit_breaker_status,
    usd_to_micros,
)
from src.kc.modules.usage.service import (
    QuotaExceededError,
    check_and_consume_quota,
    get_user_usage_summary,
    refund_usage_event,
    upsert_search_limits,
)
from src.kc.modules.vault.importer import VaultArchiveError, validate_and_read_vault_zip
from src.kc.modules.vault.jobs import (
    launch_detached_vault_export_job,
    launch_detached_vault_import_job,
    vault_task_registry,
)
from src.kc.modules.vault.schema import (
    MAX_VAULT_ZIP_BYTES,
    VAULT_GENERATOR_PROMPT,
    VAULT_SCHEMA_VERSION,
    stage_progress,
)
from src.kc.modules.websearch.service import WebSearchRestrictedError

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
install_secret_redaction_filter()


def _install_windows_proactor_noise_filter() -> None:
    """Suppress harmless Windows ProactorEventLoop WinError 10054 noise when remote peers close sockets."""
    if sys.platform != "win32":
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    prev_handler = loop.get_exception_handler()

    def _handler(cur_loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        exc = context.get("exception")
        msg = str(context.get("message") or "")
        if (
            isinstance(exc, ConnectionResetError)
            and getattr(exc, "winerror", None) == 10054
            and "_ProactorBasePipeTransport._call_connection_lost" in msg
        ):
            return
        if prev_handler is not None:
            prev_handler(cur_loop, context)
        else:
            cur_loop.default_exception_handler(context)

    loop.set_exception_handler(_handler)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Keep startup free of blocking DB calls/migrations so Cloud Run binds $PORT immediately;
    # the research checkpointer initializes lazily on first use.
    _install_windows_proactor_noise_filter()
    tasks: list[asyncio.Task[object]] = []
    registered_wakeups: list[tuple[str, asyncio.Event]] = []
    if settings.run_local_workers or settings.run_ingest_workers_in_api:
        from src.kc.worker.runner import run_worker

        ingest_ev = asyncio.Event()
        register_lane_wakeup("ingest", ingest_ev)
        registered_wakeups.append(("ingest", ingest_ev))
        for i in range(max(1, settings.ingest_worker_concurrency)):
            tasks.append(
                asyncio.create_task(
                    run_worker(
                        f"w-ingest-{i}",
                        job_types=INGEST_JOB_TYPES,
                        wakeup_event=ingest_ev,
                        warm_embedder_on_start=True,
                    )
                )
            )
        if settings.run_local_workers:
            bg_ev = asyncio.Event()
            register_lane_wakeup("background", bg_ev)
            registered_wakeups.append(("background", bg_ev))
            for i in range(max(1, settings.worker_concurrency)):
                tasks.append(
                    asyncio.create_task(
                        run_worker(
                            f"w-bg-{i}",
                            job_types=BACKGROUND_JOB_TYPES,
                            wakeup_event=bg_ev,
                        )
                    )
                )
    yield
    await chat_turn_manager.shutdown()
    await canvas_turn_manager.shutdown()
    await detached_research_runner.shutdown()
    await artifact_task_registry.shutdown()
    await vault_task_registry.shutdown()
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    for lane, ev in registered_wakeups:
        unregister_lane_wakeup(lane, ev)
    await close_checkpointer()
    await engine.dispose()


app = FastAPI(lifespan=lifespan)


@app.exception_handler(ResearchQuotaError)
async def _research_quota_error_handler(_request: Request, exc: ResearchQuotaError) -> JSONResponse:
    return JSONResponse(
        status_code=402,
        content={"detail": str(exc), "resets_at": exc.resets_at, "code": exc.code},
    )


def _shutdown_json_response(exc: AppShutdownError) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={"detail": exc.to_dict()},
        headers={
            "Retry-After": str(exc.retry_after_seconds),
            "X-KC-Shutdown": "daily-limit",
        },
    )


_PROJECT_PATH_UUID_RE = re.compile(
    r"/projects/([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
)


class _SelectiveGZipMiddleware:
    """Apply GZip compression to normal JSON/SVG responses while keeping SSE streams unbuffered."""

    def __init__(self, asgi_app: Any, *, minimum_size: int = 1024) -> None:
        self._raw_app = asgi_app
        self._gzip_app = GZipMiddleware(asgi_app, minimum_size=minimum_size)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") == "http":
            path = str(scope.get("path") or "")
            if "/stream" in path or path.endswith("/events"):
                await self._raw_app(scope, receive, send)
                return
        await self._gzip_app(scope, receive, send)


@app.middleware("http")
async def global_daily_limit_middleware(request: Request, call_next):
    if request.method == "OPTIONS" or request.url.path in ("/healthz", "/system/status"):
        return await call_next(request)
    try:
        assert_not_shutdown_sync()
        # Only meter mutating API requests in Postgres; read-only GET polling (/jobs, /documents, etc.)
        # still respects the circuit breaker above without burning DB connections or tripping the daily cap.
        # Run the low-cost `api_request` increment asynchronously so mutating UI actions (e.g. New Chat,
        # scene saves) never block on 4+ remote DB round-trips before entering the route handler.
        if request.method != "GET" and get_session not in app.dependency_overrides:
            async def _meter_api_request_bg() -> None:
                try:
                    await consume_global_resource(
                        None,
                        kind="api_request",
                        amount=1,
                        cap=settings.global_daily_api_requests,
                        cost_micros=usd_to_micros(settings.cost_per_api_request_usd),
                    )
                except AppShutdownError:
                    pass
                except (OSError, TimeoutError, SQLAlchemyError, RuntimeError, AttributeError) as db_exc:
                    logging.getLogger(__name__).debug("Skipping global api_request DB meter (DB unavailable): %s", db_exc)

            post_turn_tasks.spawn(_meter_api_request_bg(), name="meter-api-request")
    except AppShutdownError as exc:
        return _shutdown_json_response(exc)
    response = await call_next(request)
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and response.status_code < 500:
        path = request.url.path
        m = _PROJECT_PATH_UUID_RE.search(path)
        pid_from_query = request.query_params.get("project_uuid")
        if m:
            invalidate_project_cache(m.group(1))
        elif pid_from_query:
            invalidate_project_cache(pid_from_query)
        if path.startswith(
            ("/projects", "/upload", "/boards", "/canvas", "/invites", "/me/invites", "/jobs")
        ):
            read_response_cache.invalidate_tag("global:projects")
            read_response_cache.invalidate_tag("global:boards")
    return response


cors_origins = [
    origin.strip()
    for origin in os.environ.get(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174,http://localhost:4173,http://127.0.0.1:4173",
    ).split(",")
    if origin.strip()
]

app.add_middleware(_SelectiveGZipMiddleware, minimum_size=1024)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-KC-Shutdown", "Retry-After"],
)


@app.exception_handler(OSError)
async def db_connection_exception_handler(_request: Any, exc: OSError):
    return JSONResponse(
        status_code=503,
        content={"detail": f"Database connection unavailable: {exc}"},
    )

if settings.firebase_auth_emulator_host:
    os.environ["FIREBASE_AUTH_EMULATOR_HOST"] = settings.firebase_auth_emulator_host
firebase_admin.initialize_app(options={"projectId": settings.firebase_project_id})

MAX_ACCOUNTS_PER_DEVICE_PER_DAY = 3

CurrentUser = Annotated[dict, Depends(get_current_user)]
OptionalUser = Annotated[dict | None, Depends(get_optional_current_user)]
DBSession = Annotated[AsyncSession, Depends(get_session)]


def _resolve_serpapi_key(
    x_serpapi_key: str | None = Header(default=None, alias="X-SerpApi-Key"),
    x_serp_api_key: str | None = Header(default=None, alias="X-Serp-Api-Key"),
) -> str | None:
    """Read personal SerpApi key from frontend header X-SerpApi-Key (or legacy hyphenated X-Serp-Api-Key)."""
    cleaned = (x_serpapi_key or x_serp_api_key or "").strip()
    return cleaned or None


SerpApiKeyHeader = Annotated[str | None, Depends(_resolve_serpapi_key)]


def _http_error_for_domain_exc(exc: Exception) -> HTTPException | None:
    if isinstance(exc, AppShutdownError):
        return HTTPException(
            status_code=503,
            detail=exc.to_dict(),
            headers={
                "Retry-After": str(exc.retry_after_seconds),
                "X-KC-Shutdown": "daily-limit",
            },
        )
    if isinstance(exc, QuotaExceededError):
        if exc.scope_type == "global":
            shutdown_exc = AppShutdownError(
                reason_code=f"GLOBAL_{exc.kind.upper()}_LIMIT_EXCEEDED",
                reason_detail=str(exc),
            )
            return HTTPException(
                status_code=503,
                detail=shutdown_exc.to_dict(),
                headers={
                    "Retry-After": str(shutdown_exc.retry_after_seconds),
                    "X-KC-Shutdown": "daily-limit",
                },
            )
        return HTTPException(status_code=429, detail=exc.to_dict())
    if isinstance(exc, BYOKConfigurationError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, openai.RateLimitError):
        return HTTPException(
            status_code=429,
            detail={
                "code": "UPSTREAM_RATE_LIMITED",
                "message": (
                    "The selected model is temporarily rate-limited upstream. "
                    "Please try another model or retry shortly."
                ),
            },
        )
    if isinstance(exc, openai.APIStatusError):
        if exc.status_code == 429:
            return HTTPException(
                status_code=429,
                detail={
                    "code": "UPSTREAM_RATE_LIMITED",
                    "message": (
                        "The selected model is temporarily rate-limited upstream. "
                        "Please try another model or retry shortly."
                    ),
                },
            )
        if exc.status_code == 504:
            return HTTPException(
                status_code=504,
                detail={
                    "code": "UPSTREAM_TIMEOUT",
                    "message": (
                        "The selected model took too long to respond. Try switching to a faster model or setting Reasoning Effort to Low."
                    ),
                },
            )
        if exc.status_code in (502, 503, 529):
            return HTTPException(
                status_code=503,
                detail={
                    "code": "UPSTREAM_LLM_ERROR",
                    "message": (
                        f"The selected AI model is temporarily unavailable upstream (HTTP {exc.status_code}). "
                        "Please retry in a moment or switch to a faster model."
                    ),
                },
            )
        return HTTPException(
            status_code=502,
            detail={
                "code": "UPSTREAM_LLM_ERROR",
                "message": scrub_secrets(str(exc)),
            },
        )
    if isinstance(exc, TimeoutError):
        return HTTPException(
            status_code=504,
            detail={
                "code": "UPSTREAM_TIMEOUT",
                "message": (
                    "The selected model took too long to respond. Try switching to a faster model or setting Reasoning Effort to Low."
                ),
            },
        )
    if isinstance(exc, SharingError):
        return HTTPException(status_code=exc.status_code, detail=str(exc))
    if isinstance(exc, WebSearchRestrictedError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, ConversationWindowFullError):
        return HTTPException(status_code=409, detail=exc.to_dict())
    if isinstance(exc, CanvasBoardLimitError):
        return HTTPException(status_code=409, detail=exc.to_dict())
    if isinstance(exc, CanvasRevisionConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, ResearchConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, InvalidInterruptPayloadError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, ResearchQuotaError):
        return HTTPException(status_code=402, detail=exc.to_dict())
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, LookupError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    return None


def _raise_domain_http_error(exc: Exception) -> NoReturn:
    http_exc = _http_error_for_domain_exc(exc)
    if http_exc is not None:
        raise http_exc from exc
    raise exc


async def _ensure_member(
    session: AsyncSession,
    *,
    project_uuid: uuid.UUID,
    user_uuid: str,
    require_write: bool = False,
    min_role: ProjectRole | None = None,
) -> str:
    effective_min: ProjectRole = min_role or ("edit" if require_write else "view")
    try:
        return await require_role(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user_uuid),
            min_role=effective_min,
        )
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc


def _resolve_request_app_origin(request: Request) -> str | None:
    origin = (request.headers.get("origin") or "").strip().rstrip("/")
    if origin and origin in cors_origins:
        return origin
    return None


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}


@app.get("/system/status")
async def system_status():
    return await get_circuit_breaker_status(session=None)


@app.get("/")
async def root():
    return {"message": "Hello World"}


@app.get("/auth/me")
async def auth_me(user: CurrentUser):
    created_at = user.get("created_at")
    return {
        "user_uuid": str(user["user_uuid"]),
        "email": user.get("email"),
        "display_name": user.get("display_name"),
        "plan": user.get("plan") or "free",
        "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
    }


class ExpertiseItem(BaseModel):
    area: str = Field(min_length=1, max_length=120)
    level: Literal["beginner", "intermediate", "advanced", "expert"]


class UserProfileIn(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    profession: str | None = Field(default=None, max_length=160)
    interests: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(default_factory=list, max_length=20)
    expertise: list[ExpertiseItem] = Field(default_factory=list, max_length=20)


@app.get("/me/profile")
async def get_my_profile(user: CurrentUser, session: DBSession):
    row = (
        await session.execute(
            text(
                """
                SELECT name, profession, interests, expertise, updated_at
                FROM user_profiles
                WHERE user_uuid = :u
                """
            ),
            {"u": str(user["user_uuid"])},
        )
    ).mappings().first()
    if row is None:
        return {}
    raw_expertise = row.get("expertise")
    if isinstance(raw_expertise, str):
        try:
            raw_expertise = json.loads(raw_expertise)
        except ValueError:
            raw_expertise = []
    return {
        "name": row.get("name"),
        "profession": row.get("profession"),
        "interests": list(row.get("interests") or []),
        "expertise": list(raw_expertise or []),
        "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
    }


@app.put("/me/profile")
async def put_my_profile(body: UserProfileIn, user: CurrentUser, session: DBSession):
    clean_name = body.name.strip() if body.name and body.name.strip() else None
    clean_prof = body.profession.strip() if body.profession and body.profession.strip() else None
    clean_interests = [item.strip() for item in body.interests if item and item.strip()][:30]
    clean_expertise = [
        {"area": item.area.strip(), "level": item.level}
        for item in body.expertise[:30]
        if item.area.strip()
    ]
    row = (
        await session.execute(
            text(
                """
                INSERT INTO user_profiles (user_uuid, name, profession, interests, expertise, updated_at)
                VALUES (:u, :name, :profession, :interests, CAST(:expertise AS jsonb), now())
                ON CONFLICT (user_uuid) DO UPDATE
                SET name = EXCLUDED.name,
                    profession = EXCLUDED.profession,
                    interests = EXCLUDED.interests,
                    expertise = EXCLUDED.expertise,
                    updated_at = now()
                RETURNING name, profession, interests, expertise, updated_at
                """
            ),
            {
                "u": str(user["user_uuid"]),
                "name": clean_name,
                "profession": clean_prof,
                "interests": clean_interests,
                "expertise": json.dumps(clean_expertise),
            },
        )
    ).mappings().one()
    if clean_name:
        await session.execute(
            text("UPDATE users SET display_name = :name WHERE user_uuid = :u"),
            {"name": clean_name, "u": str(user["user_uuid"])},
        )
    await session.commit()
    if clean_name:
        invalidate_user_cache(str(user["user_uuid"]))
    return {
        "name": row.get("name"),
        "profession": row.get("profession"),
        "interests": list(row.get("interests") or []),
        "expertise": clean_expertise,
        "updated_at": row["updated_at"].isoformat() if row.get("updated_at") else None,
    }


@app.delete("/me/profile")
async def delete_my_profile(user: CurrentUser, session: DBSession):
    await session.execute(
        text("DELETE FROM user_profiles WHERE user_uuid = :u"),
        {"u": str(user["user_uuid"])},
    )
    await session.commit()
    return {"deleted": True}


MODEL_TIER_NAMES = ("light", "medium", "reasoning")


def _configured_model_sets() -> tuple[str, ...]:
    return tuple(settings.model_sets.keys())


@app.get("/models/catalog")
async def get_models_catalog(user: CurrentUser) -> dict[str, dict[str, list[str]]]:
    _ = user
    out: dict[str, dict[str, list[str]]] = {}
    for set_name in _configured_model_sets():
        allowed = sorted(allowed_models_for_set(set_name))  # type: ignore[arg-type]
        out[set_name] = {tier: list(allowed) for tier in MODEL_TIER_NAMES}
    return out


@app.get("/me/model-sets")
async def get_my_model_sets(user: CurrentUser, session: DBSession):
    return {
        name: await load_user_tier_map(session, user_uuid=str(user["user_uuid"]), set_name=name)  # type: ignore[arg-type]
        for name in _configured_model_sets()
    }


@app.put("/me/model-sets/{set_name}")
async def put_my_model_set(set_name: str, body: dict[str, str], user: CurrentUser, session: DBSession):
    if set_name not in _configured_model_sets():
        raise HTTPException(422, f"Unknown model set {set_name!r}")
    allowed = allowed_models_for_set(set_name)  # type: ignore[arg-type]
    for tier, model in body.items():
        if tier not in MODEL_TIER_NAMES:
            raise HTTPException(422, f"Unknown tier {tier!r}")
        if model not in allowed:
            raise HTTPException(422, f"Model {model!r} is not allowed for set {set_name!r}")
    for tier, model in body.items():
        await session.execute(
            text(
                """
                INSERT INTO user_model_prefs (user_uuid, set_name, tier, model)
                VALUES (:u, :s, :t, :m)
                ON CONFLICT (user_uuid, set_name, tier) DO UPDATE SET model = EXCLUDED.model
                """
            ),
            {"u": str(user["user_uuid"]), "s": set_name, "t": tier, "m": model},
        )
    await session.commit()
    return await load_user_tier_map(session, user_uuid=str(user["user_uuid"]), set_name=set_name)  # type: ignore[arg-type]


@app.delete("/me/model-sets/{set_name}")
async def delete_my_model_set(set_name: str, user: CurrentUser, session: DBSession):
    if set_name not in _configured_model_sets():
        raise HTTPException(422, f"Unknown model set {set_name!r}")
    await session.execute(
        text("DELETE FROM user_model_prefs WHERE user_uuid = :u AND set_name = :s"),
        {"u": str(user["user_uuid"]), "s": set_name},
    )
    await session.commit()
    return {"deleted": True}


@app.post("/session/start")
async def session_start(user: CurrentUser, session: DBSession, x_device_id: str = Header(...)):
    # Serialise per device so two concurrent 4th sign-ins can't both pass the count.
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:d))"), {"d": x_device_id})
    others = (
        await session.execute(
            text(
                """
                SELECT count(*) FROM account_devices
                WHERE device_id = :d AND user_uuid <> :u
                  AND (last_login_at AT TIME ZONE 'Asia/Kolkata')::date = (now() AT TIME ZONE 'Asia/Kolkata')::date
                """
            ),
            {"d": x_device_id, "u": user["user_uuid"]},
        )
    ).scalar_one()
    if others >= MAX_ACCOUNTS_PER_DEVICE_PER_DAY:
        await session.rollback()
        raise HTTPException(403, "Too many accounts have signed in from this device today")
    await session.execute(
        text(
            """
            INSERT INTO devices (device_id) VALUES (:d)
            ON CONFLICT (device_id) DO UPDATE SET last_seen_at = now()
            """
        ),
        {"d": x_device_id},
    )
    await session.execute(
        text(
            """
            INSERT INTO account_devices (user_uuid, device_id) VALUES (:u, :d)
            ON CONFLICT (user_uuid, device_id) DO UPDATE SET last_login_at = now()
            """
        ),
        {"u": user["user_uuid"], "d": x_device_id},
    )
    await session.commit()
    return {"ok": True}


def _serialize_project_row(row: Any, *, invites: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    summary_updated = row.get("summary_updated_at")
    return {
        "project_uuid": str(row["project_uuid"]),
        "name": row["name"],
        "description": row.get("description"),
        "summary_md": row.get("summary_md"),
        "summary_updated_at": (
            summary_updated.isoformat() if hasattr(summary_updated, "isoformat") else summary_updated
        ),
        "summary_status": str(row.get("summary_status") or "idle"),
        "summary_error": row.get("summary_error"),
        "summary_source_count": int(row.get("summary_source_count") or 0),
        "role": row.get("role", "owner"),
        "created_by": str(row["created_by"]),
        "max_members": int(row["max_members"] if row.get("max_members") is not None else 4),
        "max_docs": int(row["max_docs"] if row.get("max_docs") is not None else 50),
        "max_chunks": int(row["max_chunks"] if row.get("max_chunks") is not None else 15000),
        "max_graph_nodes": int(row["max_graph_nodes"] if row.get("max_graph_nodes") is not None else 1000),
        "daily_llm_calls": int(
            row["daily_llm_calls"]
            if row.get("daily_llm_calls") is not None
            else settings.project_default_daily_llm_calls
        ),
        "daily_uploads": int(
            row["daily_uploads"]
            if row.get("daily_uploads") is not None
            else settings.project_default_daily_uploads
        ),
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
        "doc_count": int(row.get("doc_count") or 0),
        "convo_count": int(row.get("convo_count") or 0),
        "member_count": int(row.get("member_count") if row.get("member_count") is not None else 1),
        "pending_invite_count": int(
            row.get("pending_invite_count")
            if row.get("pending_invite_count") is not None
            else len(invites or [])
        ),
        "invites": invites or [],
    }


@app.post("/projects")
async def create_project(name: str, user: CurrentUser, session: DBSession):
    created = (
        await session.execute(
            text(
                """
                INSERT INTO projects(name, created_by)
                VALUES (:n, :u)
                RETURNING project_uuid, name, created_by, max_members, max_docs, max_chunks,
                          max_graph_nodes, daily_llm_calls, daily_uploads, created_at
                """
            ),
            {"n": name.strip(), "u": user["user_uuid"]},
        )
    ).mappings().one()
    await session.execute(
        text(
            """
            INSERT INTO project_members(project_uuid, user_uuid, role)
            VALUES (:p, :u, 'owner')
            """
        ),
        {"p": created["project_uuid"], "u": user["user_uuid"]},
    )
    await session.commit()
    return _serialize_project_row({**dict(created), "role": "owner", "doc_count": 0, "convo_count": 0}, invites=[])


@app.get("/projects")
async def list_projects(user: CurrentUser, session: DBSession):
    u_str = str(user["user_uuid"])
    use_cache = isinstance(session, AsyncSession)
    cache_key = f"projects:{u_str}"
    if use_cache:
        hit, cached = read_response_cache.get(cache_key)
        if hit:
            return cached

    if use_cache:
        rows = (
            await session.execute(
                text(
                    """
                    SELECT p.project_uuid, p.name, p.description, p.summary_md, p.summary_updated_at,
                           p.summary_status, p.summary_error, p.summary_source_count,
                           m.role, p.created_by, p.max_members, p.max_docs,
                           p.max_chunks, p.max_graph_nodes, p.daily_llm_calls, p.daily_uploads,
                           p.created_at,
                           (
                               SELECT count(*) FROM documents d
                               WHERE d.project_uuid = p.project_uuid AND d.deleted_at IS NULL
                           ) AS doc_count,
                           (
                               SELECT count(*) FROM conversations c
                               WHERE c.project_uuid = p.project_uuid AND c.deleted_at IS NULL
                                 AND (c.visibility = 'shared' OR c.created_by = :u)
                           ) AS convo_count,
                           (
                               SELECT count(*) FROM project_members pm2
                               JOIN users u2 ON u2.user_uuid = pm2.user_uuid
                               WHERE pm2.project_uuid = p.project_uuid AND u2.deleted_at IS NULL
                           ) AS member_count,
                           (
                               SELECT count(*) FROM invites inv_cnt
                               WHERE inv_cnt.project_uuid = p.project_uuid
                                 AND inv_cnt.accepted_at IS NULL
                                 AND inv_cnt.declined_at IS NULL
                                 AND inv_cnt.revoked_at IS NULL
                                 AND inv_cnt.expires_at > now()
                           ) AS pending_invite_count,
                           CASE WHEN m.role = 'owner' THEN coalesce(
                               (
                                   SELECT jsonb_agg(
                                       jsonb_build_object(
                                           'invite_uuid', inv.invite_uuid,
                                           'project_uuid', inv.project_uuid,
                                           'email', inv.email,
                                           'role', inv.role,
                                           'invited_by', inv.invited_by,
                                           'expires_at', inv.expires_at,
                                           'accepted_at', inv.accepted_at,
                                           'created_at', inv.created_at
                                       )
                                       ORDER BY inv.created_at ASC
                                   )
                                   FROM invites inv
                                   WHERE inv.project_uuid = p.project_uuid
                                     AND inv.accepted_at IS NULL
                                     AND inv.declined_at IS NULL
                                     AND inv.revoked_at IS NULL
                                     AND inv.expires_at > now()
                               ),
                               '[]'::jsonb
                           ) ELSE '[]'::jsonb END AS invites_json
                    FROM project_members m
                    JOIN projects p USING (project_uuid)
                    WHERE m.user_uuid = :u AND p.deleted_at IS NULL
                    ORDER BY p.created_at DESC
                    """
                ),
                {"u": user["user_uuid"]},
            )
        ).mappings().all()
        result: list[dict[str, Any]] = []
        tags = {user_tag(u_str), "global:projects"}
        for r in rows:
            pid = str(r["project_uuid"])
            tags.add(project_tag(pid))
            raw_invs = r.get("invites_json") or []
            if isinstance(raw_invs, str):
                raw_invs = json.loads(raw_invs)
            invs = [
                {
                    "invite_uuid": str(ir["invite_uuid"]),
                    "project_uuid": pid,
                    "email": ir["email"],
                    "role": ir["role"],
                    "invited_by": str(ir["invited_by"]),
                    "expires_at": ir.get("expires_at"),
                    "accepted_at": ir.get("accepted_at"),
                    "created_at": ir.get("created_at"),
                }
                for ir in raw_invs
            ]
            result.append(_serialize_project_row(r, invites=invs))
        read_response_cache.set(cache_key, result, ttl=30.0, tags=tags)
        return result

    rows = (
        await session.execute(
            text(
                """
                SELECT p.project_uuid, p.name, p.description, p.summary_md, p.summary_updated_at,
                       p.summary_status, p.summary_error, p.summary_source_count,
                       m.role, p.created_by, p.max_members, p.max_docs,
                       p.max_chunks, p.max_graph_nodes, p.daily_llm_calls, p.daily_uploads,
                       p.created_at,
                       (
                           SELECT count(*) FROM documents d
                           WHERE d.project_uuid = p.project_uuid AND d.deleted_at IS NULL
                       ) AS doc_count,
                       (
                           SELECT count(*) FROM conversations c
                           WHERE c.project_uuid = p.project_uuid AND c.deleted_at IS NULL
                             AND (c.visibility = 'shared' OR c.created_by = :u)
                       ) AS convo_count
                FROM project_members m
                JOIN projects p USING (project_uuid)
                WHERE m.user_uuid = :u AND p.deleted_at IS NULL
                ORDER BY p.created_at DESC
                """
            ),
            {"u": user["user_uuid"]},
        )
    ).mappings().all()

    project_ids = [str(r["project_uuid"]) for r in rows]
    invites_by_project: dict[str, list[dict[str, Any]]] = {pid: [] for pid in project_ids}
    if project_ids:
        inv_rows = (
            await session.execute(
                text(
                    """
                    SELECT invite_uuid, project_uuid, email, role, invited_by,
                           expires_at, accepted_at, created_at
                    FROM invites
                    WHERE project_uuid = ANY(CAST(:pids AS uuid[]))
                    ORDER BY created_at ASC
                    """
                ),
                {"pids": project_ids},
            )
        ).mappings().all()
        for ir in inv_rows:
            pid = str(ir["project_uuid"])
            invites_by_project.setdefault(pid, []).append(
                {
                    "invite_uuid": str(ir["invite_uuid"]),
                    "project_uuid": pid,
                    "email": ir["email"],
                    "role": ir["role"],
                    "invited_by": str(ir["invited_by"]),
                    "expires_at": ir["expires_at"].isoformat() if ir["expires_at"] else None,
                    "accepted_at": ir["accepted_at"].isoformat() if ir["accepted_at"] else None,
                    "created_at": ir["created_at"].isoformat() if ir["created_at"] else None,
                }
            )

    return [
        _serialize_project_row(r, invites=invites_by_project.get(str(r["project_uuid"]), []))
        for r in rows
    ]


class UpdateProjectRequest(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)


@app.patch("/projects/{project_uuid}")
async def update_project(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    name: str | None = None,
    body: UpdateProjectRequest | None = None,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    set_clauses: list[str] = []
    params: dict[str, Any] = {"p": str(project_uuid)}
    effective_name = name if name is not None else (body.name if body is not None else None)
    if effective_name is not None:
        clean_name = effective_name.strip()
        if not clean_name:
            raise HTTPException(400, "Project name cannot be empty")
        set_clauses.append("name = :n")
        params["n"] = clean_name
    if body is not None and "description" in body.model_fields_set:
        clean_desc = body.description.strip() if isinstance(body.description, str) and body.description.strip() else None
        set_clauses.append("description = :desc")
        params["desc"] = clean_desc
    if not set_clauses:
        raise HTTPException(400, "Provide name or description to update")
    updated = (
        await session.execute(
            text(
                f"UPDATE projects SET {', '.join(set_clauses)} "
                "WHERE project_uuid = :p AND deleted_at IS NULL "
                "RETURNING project_uuid, name, description"
            ),
            params,
        )
    ).mappings().first()
    if updated is None:
        raise HTTPException(404, "Project not found")
    await session.commit()
    return {
        "project_uuid": str(updated["project_uuid"]),
        "name": updated["name"],
        "description": updated.get("description"),
    }


@app.get("/projects/{project_uuid}/summary")
async def read_project_summary(project_uuid: uuid.UUID, user: CurrentUser, session: DBSession):
    """Return the persisted LLM project summary immediately without triggering on-the-spot generation."""
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    p_str = str(project_uuid)
    use_cache = isinstance(session, AsyncSession)
    cache_key = f"summary:{p_str}"
    if use_cache:
        hit, cached = read_response_cache.get(cache_key)
        if hit:
            return cached
    summary = await get_project_summary(session, p_str)
    if summary is None:
        raise HTTPException(404, "Project not found")
    if use_cache:
        ttl = 3.0 if summary.get("summary_status") in ("queued", "generating") else 30.0
        read_response_cache.set(cache_key, summary, ttl=ttl, tags=(project_tag(p_str),))
    return summary


@app.post("/projects/{project_uuid}/summary/refresh", status_code=202)
async def refresh_project_summary(project_uuid: uuid.UUID, user: CurrentUser, session: DBSession):
    """Enqueue an asynchronous refresh of the persisted LLM project summary."""
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    return await enqueue_project_summary_refresh(
        session,
        project_uuid=str(project_uuid),
        user_uuid=str(user["user_uuid"]),
        trigger="manual",
        use_queue_worker=_has_background_worker(),
    )


@app.delete("/projects/{project_uuid}")
async def delete_project(project_uuid: uuid.UUID, user: CurrentUser, session: DBSession):
    role = await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    if role != "owner":
        raise HTTPException(403, "Only the project owner can delete a workspace")
    deleted = (
        await session.execute(
            text(
                """
                UPDATE projects
                SET deleted_at = now()
                WHERE project_uuid = :p AND deleted_at IS NULL
                RETURNING project_uuid
                """
            ),
            {"p": str(project_uuid)},
        )
    ).scalar_one_or_none()
    if deleted is None:
        raise HTTPException(404, "Project not found")
    await session.commit()
    invalidate_allowed_nodes_cache(str(project_uuid))
    try:
        await purge_project_from_aura(str(project_uuid))
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).warning("Best-effort Aura purge failed on project delete (%s): %s", project_uuid, exc)
    return {"deleted": True, "project_uuid": str(deleted)}


class CreateInviteRequest(BaseModel):
    email: str = Field(min_length=3)
    role: Literal["edit", "view"] = "edit"


class UpdateRoleRequest(BaseModel):
    role: Literal["edit", "view"]


class TransferOwnershipRequest(BaseModel):
    new_owner_user_uuid: uuid.UUID


@app.get("/projects/{project_uuid}/members")
async def get_project_members_and_access(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    caller_role = await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), min_role="view"
    )
    try:
        return await list_project_access(
            session,
            project_uuid=str(project_uuid),
            caller_user_uuid=str(user["user_uuid"]),
            caller_role=caller_role,  # type: ignore[arg-type]
        )
    except Exception as exc:  # noqa: BLE001
        _raise_domain_http_error(exc)


@app.patch("/projects/{project_uuid}/members/{member_user_uuid}")
async def patch_project_member_role(
    project_uuid: uuid.UUID,
    member_user_uuid: uuid.UUID,
    body: UpdateRoleRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), min_role="owner"
    )
    try:
        return await update_member_role(
            session,
            project_uuid=str(project_uuid),
            target_user_uuid=str(member_user_uuid),
            new_role=body.role,
        )
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.delete("/projects/{project_uuid}/members/{member_user_uuid}")
async def delete_project_member(
    project_uuid: uuid.UUID,
    member_user_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), min_role="owner"
    )
    try:
        return await remove_member(
            session,
            project_uuid=str(project_uuid),
            target_user_uuid=str(member_user_uuid),
        )
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/projects/{project_uuid}/leave")
async def leave_project_route(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), min_role="view"
    )
    try:
        return await leave_project(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
        )
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/projects/{project_uuid}/transfer-ownership")
async def transfer_project_ownership_route(
    project_uuid: uuid.UUID,
    body: TransferOwnershipRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), min_role="owner"
    )
    try:
        return await transfer_ownership(
            session,
            project_uuid=str(project_uuid),
            current_owner_uuid=str(user["user_uuid"]),
            new_owner_uuid=str(body.new_owner_user_uuid),
        )
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/projects/{project_uuid}/invites")
async def create_project_invite(
    project_uuid: uuid.UUID,
    body: CreateInviteRequest,
    request: Request,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), min_role="owner"
    )
    try:
        return await create_invite(
            session,
            project_uuid=str(project_uuid),
            inviter_user=user,
            email=body.email,
            role=body.role,
            app_origin=_resolve_request_app_origin(request),
        )
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.patch("/projects/{project_uuid}/invites/{invite_uuid}")
async def patch_project_invite_role(
    project_uuid: uuid.UUID,
    invite_uuid: uuid.UUID,
    body: UpdateRoleRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), min_role="owner"
    )
    try:
        return await update_invite_role(
            session,
            project_uuid=str(project_uuid),
            invite_uuid=str(invite_uuid),
            role=body.role,
        )
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/projects/{project_uuid}/invites/{invite_uuid}/resend")
async def resend_project_invite_route(
    project_uuid: uuid.UUID,
    invite_uuid: uuid.UUID,
    request: Request,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), min_role="owner"
    )
    try:
        return await resend_invite(
            session,
            project_uuid=str(project_uuid),
            invite_uuid=str(invite_uuid),
            inviter_user=user,
            app_origin=_resolve_request_app_origin(request),
        )
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.delete("/projects/{project_uuid}/invites/{invite_uuid}")
async def delete_project_invite(
    project_uuid: uuid.UUID,
    invite_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), min_role="owner"
    )
    try:
        return await revoke_invite(
            session,
            project_uuid=str(project_uuid),
            invite_uuid=str(invite_uuid),
        )
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.get("/me/invites")
async def get_my_pending_invites(
    user: CurrentUser,
    session: DBSession,
):
    return await list_my_pending_invites(session, user_email=str(user.get("email") or ""))


@app.post("/me/invites/{invite_uuid}/accept")
async def accept_my_invite_route(
    invite_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    try:
        return await accept_invite(session, user=user, invite_uuid=str(invite_uuid))
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/me/invites/{invite_uuid}/decline")
async def decline_my_invite_route(
    invite_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    try:
        return await decline_invite(session, user=user, invite_uuid=str(invite_uuid))
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.get("/invites/{token}")
async def preview_invite_by_token_route(
    token: str,
    session: DBSession,
    user: OptionalUser = None,
):
    try:
        return await get_invite_preview_by_token(
            session,
            raw_token=token,
            current_user=user,
        )
    except Exception as exc:  # noqa: BLE001
        _raise_domain_http_error(exc)


@app.post("/invites/{token}/accept")
async def accept_invite_by_token_route(
    token: str,
    user: CurrentUser,
    session: DBSession,
):
    try:
        return await accept_invite(session, user=user, raw_token=token)
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/invites/{token}/decline")
async def decline_invite_by_token_route(
    token: str,
    user: CurrentUser,
    session: DBSession,
):
    try:
        return await decline_invite(session, user=user, raw_token=token)
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)





_IN_PROGRESS_DOC_STATUSES = frozenset({"pending", "uploaded", "queued", "processing", "uploading"})


@app.post("/upload")
async def upload(project_uuid: uuid.UUID, user: CurrentUser, session: DBSession, file: UploadFile = File(...)):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    ext = await verify_file_type(file)
    size, doc_hash = await verify_file_size(file)

    doc_uuid = (
        await session.execute(
            text(
                """
                INSERT INTO documents (project_uuid, filename, doc_hash, mime_type, size_bytes, uploaded_by)
                VALUES (:p, :fn, :doc_hash, :mt, :size, :u)
                ON CONFLICT (project_uuid, doc_hash) DO UPDATE
                SET status = 'pending', error = NULL, deleted_at = NULL, filename = EXCLUDED.filename
                WHERE documents.status IN ('failed', 'pending') OR documents.deleted_at IS NOT NULL
                RETURNING doc_uuid
                """
            ),
            {
                "p": project_uuid,
                "fn": file.filename,
                "doc_hash": doc_hash,
                "mt": file.content_type,
                "size": size,
                "u": user["user_uuid"],
            },
        )
    ).scalar_one_or_none()

    if doc_uuid is None:
        existing_uuid = (
            await session.execute(
                text(
                    """
                    SELECT doc_uuid FROM documents
                    WHERE project_uuid = :p AND doc_hash = :doc_hash AND deleted_at IS NULL
                    """
                ),
                {"p": project_uuid, "doc_hash": doc_hash},
            )
        ).scalar_one()
        existing_job = (
            await session.execute(
                text("SELECT job_id FROM jobs WHERE idempotency_key = :key"),
                {"key": f"ingest:{existing_uuid}"},
            )
        ).scalar_one_or_none()
        return {"doc_uuid": existing_uuid, "job_uuid": existing_job, "duplicate": True}

    try:
        upload_event_uuid = await check_and_consume_quota(
            session,
            user_uuid=str(user["user_uuid"]),
            project_uuid=str(project_uuid),
            kind="doc_upload",
            amount=1,
        )
        await consume_global_resource(
            session,
            kind="upload_bytes",
            amount=size,
            cap=settings.global_daily_upload_mb * 1024 * 1024,
            cost_micros=0,
        )
        await session.commit()
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)

    path = f"{project_uuid}/{doc_uuid}{ext}"
    try:
        await upload_file(file, path)
    except Exception as e:
        await refund_usage_event(session, upload_event_uuid)
        await session.execute(
            text("UPDATE documents SET status = 'failed', error = :e WHERE doc_uuid = :d"),
            {"e": str(e), "d": doc_uuid},
        )
        await session.commit()
        raise HTTPException(502, "Storage upload failed")
    await session.execute(
        text("UPDATE documents SET status = 'uploaded', storage_path = :p WHERE doc_uuid = :d"),
        {"p": path, "d": doc_uuid},
    )
    job_uuid = (
        await session.execute(
            text(
                """
                INSERT INTO jobs (project_uuid, user_uuid, doc_uuid, type, idempotency_key)
                VALUES (:pid, :uid, :docid, 'ingest', :key)
                ON CONFLICT (idempotency_key) DO UPDATE
                SET status = 'queued',
                    attempts = 0,
                    run_after = now(),
                    error = NULL,
                    stage = NULL,
                    cancel_requested = false,
                    locked_by = NULL,
                    locked_until = NULL,
                    finished_at = NULL
                WHERE jobs.status IN ('failed', 'dead', 'cancelled', 'succeeded')
                RETURNING job_id
                """
            ),
            {"pid": project_uuid, "uid": user["user_uuid"], "docid": doc_uuid, "key": f"ingest:{doc_uuid}"},
        )
    ).scalar_one_or_none()
    await emit_pg_job_notify(session, "ingest")
    await session.commit()
    invalidate_project_cache(str(project_uuid))
    notify_job_enqueued("ingest")
    if not settings.run_ingest_workers_in_api:
        trigger_worker_background()
    return {"doc_uuid": doc_uuid, "job_uuid": job_uuid}


# ---------------------------------------------------------------------------
# Documents & Jobs (T053, T054, T100)
# ---------------------------------------------------------------------------


@app.get("/projects/{project_uuid}/documents")
async def list_project_documents(project_uuid: uuid.UUID, user: CurrentUser, session: DBSession):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    p_str = str(project_uuid)
    use_cache = isinstance(session, AsyncSession)
    cache_key = f"documents:{p_str}"
    if use_cache:
        hit, cached = read_response_cache.get(cache_key)
        if hit:
            return cached
    rows = (
        await session.execute(
            text(
                """
                SELECT doc_uuid, project_uuid, filename, doc_hash, uploaded_by, mime_type,
                       size_bytes, storage_path, status, doc_kind, description, page_count,
                       error, created_at
                FROM documents
                WHERE project_uuid = :p AND deleted_at IS NULL
                ORDER BY created_at DESC
                """
            ),
            {"p": p_str},
        )
    ).mappings().all()
    payload = [
        {
            "doc_uuid": str(r["doc_uuid"]),
            "project_uuid": str(r["project_uuid"]),
            "filename": r["filename"],
            "doc_hash": r["doc_hash"],
            "uploaded_by": str(r["uploaded_by"]),
            "mime_type": r["mime_type"],
            "size_bytes": r["size_bytes"],
            "storage_path": r["storage_path"],
            "status": r["status"],
            "doc_kind": r["doc_kind"] or "other",
            "description": r["description"] or "",
            "page_count": r["page_count"],
            "error": r["error"],
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
        }
        for r in rows
    ]
    if use_cache:
        has_in_progress = any(d["status"] in _IN_PROGRESS_DOC_STATUSES for d in payload)
        read_response_cache.set(
            cache_key,
            payload,
            ttl=2.0 if has_in_progress else 20.0,
            tags=(project_tag(p_str),),
        )
    return payload


@app.delete("/projects/{project_uuid}/documents/{doc_uuid}")
async def soft_delete_document(project_uuid: uuid.UUID, doc_uuid: uuid.UUID, user: CurrentUser, session: DBSession):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    cascade = await delete_document_cascade(
        session,
        project_uuid=str(project_uuid),
        doc_uuid=str(doc_uuid),
        actor_user=str(user["user_uuid"]),
    )
    if not cascade.get("deleted"):
        raise HTTPException(404, "Document not found")
    await session.commit()
    invalidate_allowed_nodes_cache(str(project_uuid))
    if cascade.get("deleted_nodes") or cascade.get("deleted_edges"):
        try:
            await sync_project_to_aura(str(project_uuid))
        except Exception as sync_exc:  # noqa: BLE001
            logger.warning("Aura sync skipped after document delete (%s): %s", doc_uuid, scrub_secrets(str(sync_exc)))
    try:
        await enqueue_project_summary_refresh(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
            trigger="delete",
            use_queue_worker=_has_background_worker(),
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("Project summary enqueue skipped after delete: %s", exc)
    return cascade


@app.get("/projects/{project_uuid}/documents/{doc_uuid}/chunks")
async def list_document_chunks(project_uuid: uuid.UUID, doc_uuid: uuid.UUID, user: CurrentUser, session: DBSession):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    rows = (
        await session.execute(
            text(
                """
                SELECT chunk_id, doc_uuid, ordinal, kind, heading_path,
                       page_start, page_end, text, payload
                FROM chunks
                WHERE project_uuid = :p AND doc_uuid = :d
                ORDER BY page_start ASC NULLS LAST, ordinal ASC
                """
            ),
            {"p": str(project_uuid), "d": str(doc_uuid)},
        )
    ).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        row_dict = dict(r)
        page_label, p_start, p_end, para_start, para_end = format_page_paragraph_label(row_dict)
        out.append(
            {
                "chunk_id": str(r["chunk_id"]),
                "doc_uuid": str(r["doc_uuid"]),
                "ordinal": int(r["ordinal"] or 0),
                "kind": r["kind"] or "text",
                "heading_path": r["heading_path"] or "Root Section",
                "page_start": p_start,
                "page_end": p_end,
                "para_start": para_start,
                "para_end": para_end,
                "page_label": page_label,
                "text": r["text"] or "",
                "payload": r["payload"] or {},
            }
        )
    return out


@app.post("/projects/{project_uuid}/documents/{doc_uuid}/conflicts")
async def document_conflicts(project_uuid: uuid.UUID, doc_uuid: uuid.UUID, user: CurrentUser, session: DBSession):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    quota_ev: str | None = None
    try:
        quota_ev = await check_and_consume_quota(
            session,
            user_uuid=str(user["user_uuid"]),
            project_uuid=str(project_uuid),
            kind="llm_call",
            amount=1,
        )
        res = await check_document_conflicts(
            session,
            project_uuid=str(project_uuid),
            doc_uuid=str(doc_uuid),
        )
        if isinstance(session, AsyncSession) and res.get("conflicts"):
            try:
                async with session.begin_nested():
                    proposal = await curate_from_upload_conflicts(
                        session,
                        project_uuid=str(project_uuid),
                        doc_uuid=str(doc_uuid),
                        conflicts=res["conflicts"],
                        user_uuid=str(user["user_uuid"]),
                    )
                    if proposal:
                        res["proposal_uuid"] = proposal["proposal_uuid"]
            except Exception as cur_exc:  # noqa: BLE001
                logging.getLogger(__name__).debug("Conflict proposal persistence skipped: %s", cur_exc)
        await session.commit()
        return res
    except Exception as exc:  # noqa: BLE001
        if quota_ev is not None:
            await refund_usage_event(session, quota_ev)
        await session.rollback()
        _raise_domain_http_error(exc)


@app.get("/jobs/{job_uuid}")
async def get_job_status(job_uuid: uuid.UUID, user: CurrentUser, session: DBSession):
    row = (
        await session.execute(
            text(
                """
                SELECT j.job_id, j.project_uuid, j.user_uuid, j.doc_uuid, j.type, j.status,
                       j.stage, j.cancel_requested, j.attempts, j.max_attempts, j.error, j.created_at,
                       j.started_at, j.finished_at
                FROM jobs j
                JOIN project_members pm ON pm.project_uuid = j.project_uuid AND pm.user_uuid = :u
                WHERE j.job_id = :jid
                """
            ),
            {"jid": str(job_uuid), "u": str(user["user_uuid"])},
        )
    ).mappings().first()
    if row is None:
        raise HTTPException(404, "Job not found")
    return {
        "job_id": str(row["job_id"]),
        "project_uuid": str(row["project_uuid"]),
        "doc_uuid": str(row["doc_uuid"]) if row["doc_uuid"] else None,
        "type": row["type"],
        "status": row["status"],
        "stage": row["stage"],
        "cancel_requested": bool(row.get("cancel_requested", False)),
        "attempts": row["attempts"],
        "max_attempts": row["max_attempts"],
        "error": row["error"],
        "created_at": row["created_at"].isoformat() if row["created_at"] else None,
        "started_at": row["started_at"].isoformat() if row["started_at"] else None,
        "finished_at": row["finished_at"].isoformat() if row["finished_at"] else None,
    }


@app.get("/projects/{project_uuid}/jobs")
async def get_project_jobs(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    active_only: bool = Query(default=True),
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    p_str = str(project_uuid)
    use_cache = isinstance(session, AsyncSession)
    cache_key = f"jobs:{p_str}:{int(active_only)}"
    if use_cache:
        hit, cached = read_response_cache.get(cache_key)
        if hit:
            return cached
    jobs = await list_project_jobs(session, project_uuid=p_str, active_only=active_only)
    if use_cache:
        has_active = any(str(j.get("status") or "") in ("queued", "running") for j in jobs)
        read_response_cache.set(
            cache_key,
            jobs,
            ttl=2.0 if has_active else 15.0,
            tags=(project_tag(p_str),),
        )
    return jobs


@app.post("/jobs/{job_uuid}/cancel")
async def cancel_job(job_uuid: uuid.UUID, user: CurrentUser, session: DBSession):
    row = (
        await session.execute(
            text(
                """
                SELECT j.job_id, j.project_uuid, j.type, j.payload, pm.role
                FROM jobs j
                JOIN project_members pm ON pm.project_uuid = j.project_uuid AND pm.user_uuid = :u
                WHERE j.job_id = :jid
                """
            ),
            {"jid": str(job_uuid), "u": str(user["user_uuid"])},
        )
    ).mappings().first()
    if row is None:
        raise HTTPException(404, "Job not found")
    if str(row.get("role") or "") not in ("owner", "edit"):
        raise HTTPException(403, "Viewer role is read-only; editor or owner access is required")
    updated = await request_job_cancel(
        session,
        job_id=str(job_uuid),
        project_uuid=str(row["project_uuid"]),
    )
    raw_payload = row.get("payload")
    payload = raw_payload if isinstance(raw_payload, dict) else {}
    if row["type"] == "research" and payload.get("run_uuid"):
        run_id = str(payload["run_uuid"])
        try:
            await stop_research_run(session, run_uuid=run_id, user_uuid=str(user["user_uuid"]))
        except (LookupError, PermissionError):
            pass
    elif row["type"] == "artifact":
        artifact_task_registry.cancel(str(job_uuid))
    elif row["type"] in ("vault_export", "vault_import"):
        vault_task_registry.cancel(str(job_uuid))
    await session.commit()
    return updated


# ---------------------------------------------------------------------------
# Usage & SerpApi Search Limits (T051, T096)
# ---------------------------------------------------------------------------


@app.get("/usage")
@app.get("/me/usage")
async def read_usage(user: CurrentUser, session: DBSession):
    return await get_user_usage_summary(session, str(user["user_uuid"]))


class SearchLimitsRequest(BaseModel):
    serp_per_hour: int | None = Field(default=None, ge=0)
    serp_per_day: int | None = Field(default=None, ge=0)
    serp_per_month: int | None = Field(default=None, ge=0)


@app.put("/usage/search-limits")
async def update_search_limits(body: SearchLimitsRequest, user: CurrentUser, session: DBSession):
    try:
        saved = await upsert_search_limits(
            session,
            str(user["user_uuid"]),
            serp_per_hour=body.serp_per_hour,
            serp_per_day=body.serp_per_day,
            serp_per_month=body.serp_per_month,
        )
        await session.commit()
        return saved
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


# ---------------------------------------------------------------------------
# Conversations, Source Exclusion & Streaming Messages (T056, T057, T059)
# ---------------------------------------------------------------------------


class CreateConversationRequest(BaseModel):
    title: str | None = None
    visibility: Literal["shared", "private"] = "shared"
    kind: Literal["normal", "canvas"] = "normal"
    template_id: Literal["blank", "product_starter", "system_blueprint"] = "blank"
    carry_over_from_convo_uuid: uuid.UUID | None = None


@app.post("/projects/{project_uuid}/conversations")
async def create_project_conversation(
    project_uuid: uuid.UUID,
    body: CreateConversationRequest,
    user: CurrentUser,
    session: DBSession,
    x_llm_api_key: str | None = Header(default=None),
):
    await _ensure_member(
        session,
        project_uuid=project_uuid,
        user_uuid=str(user["user_uuid"]),
        require_write=True,
    )
    initial_summary: str | None = None
    compacted_cnt = 0
    if body.carry_over_from_convo_uuid is not None:
        try:
            src_convo = await get_accessible_conversation(
                session,
                project_uuid=str(project_uuid),
                convo_uuid=str(body.carry_over_from_convo_uuid),
                user_uuid=str(user["user_uuid"]),
            )
            compact_mode: Literal["managed", "byok"] = "byok" if x_llm_api_key else "managed"
            comp_res = await compact_conversation(
                session,
                project_uuid=str(project_uuid),
                convo_uuid=str(body.carry_over_from_convo_uuid),
                user_uuid=str(user["user_uuid"]),
                mode=compact_mode,
                byok_api_key=x_llm_api_key,
                force=True,
                keep_recent=0,
            )
            initial_summary = comp_res.get("summary") or src_convo.get("summary")
            compacted_cnt = int(
                comp_res.get("compacted_message_count")
                or src_convo.get("compacted_message_count")
                or 0
            )
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            _raise_domain_http_error(exc)

    if body.kind == "canvas":
        try:
            sess_payload = await create_canvas_session(
                session,
                project_uuid=str(project_uuid),
                user_uuid=str(user["user_uuid"]),
                title=body.title,
                visibility=body.visibility,
                template_id=body.template_id,
                initial_summary=initial_summary,
                compacted_message_count=compacted_cnt,
                commit=True,
            )
            return {
                "convo_uuid": sess_payload["convo_uuid"],
                "project_uuid": sess_payload["project_uuid"],
                "created_by": str(user["user_uuid"]),
                "title": sess_payload["conversation_title"],
                "visibility": body.visibility,
                "kind": "canvas",
                "session_uuid": sess_payload["session_uuid"],
                "board_count": len(sess_payload.get("boards") or []),
                "excluded_doc_uuids": [],
                "summary": sess_payload.get("window", {}).get("summary"),
                "compacted_message_count": sess_payload.get("window", {}).get("compacted_message_count", 0),
                "compacted_at": sess_payload.get("window", {}).get("compacted_at"),
                "message_count": 0,
                "max_messages": settings.chat_max_messages_per_conversation,
                "created_at": sess_payload.get("created_at"),
                "updated_at": sess_payload.get("updated_at"),
            }
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            _raise_domain_http_error(exc)

    convo = await create_conversation(
        session,
        project_uuid=str(project_uuid),
        user_uuid=str(user["user_uuid"]),
        title=body.title,
        visibility=body.visibility,
        kind="normal",
        initial_summary=initial_summary,
        compacted_message_count=compacted_cnt,
    )
    await session.commit()
    return convo


@app.get("/projects/{project_uuid}/conversations")
async def list_project_conversations(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    kind: Literal["all", "normal", "canvas"] = "all",
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    p_str = str(project_uuid)
    u_str = str(user["user_uuid"])
    use_cache = isinstance(session, AsyncSession)
    cache_key = f"convos:{p_str}:{u_str}:{kind}"
    if use_cache:
        hit, cached = read_response_cache.get(cache_key)
        if hit:
            return cached
    convos = await list_conversations(
        session,
        project_uuid=p_str,
        user_uuid=u_str,
        kind=kind,
    )
    if use_cache:
        has_active = any(bool(c.get("has_active_turn")) for c in convos)
        read_response_cache.set(
            cache_key,
            convos,
            ttl=3.0 if has_active else 20.0,
            tags=(project_tag(p_str), user_tag(u_str)),
        )
    return convos


@app.get("/projects/{project_uuid}/conversations/{convo_uuid}")
async def read_conversation(
    project_uuid: uuid.UUID,
    convo_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    try:
        return await get_conversation_detail(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid),
            user_uuid=str(user["user_uuid"]),
        )
    except Exception as exc:  # noqa: BLE001
        _raise_domain_http_error(exc)


class UpdateConversationRequest(BaseModel):
    title: str | None = None
    visibility: Literal["shared", "private"] | None = None


@app.patch("/projects/{project_uuid}/conversations/{convo_uuid}")
async def patch_conversation(
    project_uuid: uuid.UUID,
    convo_uuid: uuid.UUID,
    body: UpdateConversationRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    try:
        updated = await update_conversation(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid),
            user_uuid=str(user["user_uuid"]),
            title=body.title,
            visibility=body.visibility,
        )
        await session.commit()
        return updated
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.delete("/projects/{project_uuid}/conversations/{convo_uuid}")
async def remove_conversation(
    project_uuid: uuid.UUID,
    convo_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    try:
        deleted = await delete_conversation(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid),
            user_uuid=str(user["user_uuid"]),
        )
        await session.commit()
        return deleted
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


class ExcludedSourcesRequest(BaseModel):
    excluded_doc_uuids: list[uuid.UUID] = Field(default_factory=list)


@app.put("/projects/{project_uuid}/conversations/{convo_uuid}/excluded-sources")
async def update_conversation_excluded_sources(
    project_uuid: uuid.UUID,
    convo_uuid: uuid.UUID,
    body: ExcludedSourcesRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    try:
        await get_accessible_conversation(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid),
            user_uuid=str(user["user_uuid"]),
        )
        excluded = await set_conversation_excluded_sources(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid),
            excluded_doc_uuids=[str(d) for d in body.excluded_doc_uuids],
        )
        await session.commit()
        invalidate_allowed_nodes_cache(str(project_uuid))
        return {"convo_uuid": str(convo_uuid), "excluded_doc_uuids": excluded}
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


_MAX_TEMP_EXTRACT_CHARS = 16000


def _extract_binary_file_text_sync(data: bytes, ext: str) -> str:
    """Stateless in-memory text extraction for temporary chat attachments (no S3/DB/indexing)."""
    if ext in (".txt", ".md", ".csv"):
        return data.decode("utf-8", errors="replace")
    if ext == ".pdf":
        import pypdfium2

        pdf = pypdfium2.PdfDocument(data)
        try:
            pages: list[str] = []
            for idx in range(len(pdf)):
                page = pdf[idx]
                textpage = page.get_textpage()
                txt = (textpage.get_text_bounded() or "").strip()
                textpage.close()
                page.close()
                if txt:
                    pages.append(f"[Page {idx + 1}]\n{txt}")
                if sum(len(p) for p in pages) >= _MAX_TEMP_EXTRACT_CHARS + 2000:
                    break
            return "\n\n".join(pages)
        finally:
            pdf.close()
    if ext == ".docx":
        import docx

        doc = docx.Document(io.BytesIO(data))
        parts = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
        for tbl in doc.tables:
            for row in tbl.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                if any(cells):
                    parts.append(" | ".join(cells))
        return "\n".join(parts)
    if ext == ".xlsx":
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            lines: list[str] = []
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                lines.append(f"## Sheet: {sheet_name}")
                for row in ws.iter_rows(values_only=True):
                    vals = [str(v).strip() for v in row if v is not None and str(v).strip()]
                    if vals:
                        lines.append(" | ".join(vals))
                    if sum(len(line) for line in lines) >= _MAX_TEMP_EXTRACT_CHARS + 2000:
                        break
            return "\n".join(lines)
        finally:
            wb.close()
    return ""


@app.post("/projects/{project_uuid}/extract-temporary")
async def extract_temporary_attachment(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    file: UploadFile = File(...),  # noqa: B008
):
    """Extract text from a temporary chat attachment in memory without storing or indexing it."""
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    ext = await verify_file_type(file)
    size, _doc_hash = await verify_file_size(file)
    data = await file.read()
    filename = file.filename or f"attachment{ext}"

    if ext in (".png", ".jpg", ".jpeg"):
        import base64

        from langchain_core.messages import HumanMessage

        from src.kc.core.models import message_text
        from src.kc.modules.ingestion.images import _build_vision_model, describe_image

        mime = file.content_type or "image/png"
        label = await describe_image(data, mime, filename)
        parts = [label.description.strip()] if label.description else []
        if label.mermaid:
            parts.append(f"```mermaid\n{label.mermaid}\n```")
        raw_text = "\n\n".join(p for p in parts if p)
        if not raw_text:
            # Plain-text vision fallback when structured output fails on free vision models.
            try:
                b64 = base64.b64encode(data).decode()
                vis = _build_vision_model()
                reply = await vis.ainvoke(
                    [
                        HumanMessage(
                            content=[
                                {
                                    "type": "text",
                                    "text": f"Transcribe all visible text, headings, labels, numbers, and diagram structure from this image ({filename}) accurately and completely.",
                                },
                                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                            ]
                        )
                    ]
                )
                raw_text = message_text(reply).strip()
            except Exception as vis_exc:  # noqa: BLE001
                logger.warning("Plain-text temporary image fallback failed for %s: %s", filename, scrub_secrets(str(vis_exc)))
        if not raw_text:
            raise HTTPException(
                status_code=502,
                detail=f"Could not extract text or diagram content from image {filename!r}. Please retry or use a vision-capable model.",
            )
    else:
        raw_text = await asyncio.to_thread(_extract_binary_file_text_sync, data, ext)

    clean_text = raw_text.strip()
    truncated = len(clean_text) > _MAX_TEMP_EXTRACT_CHARS
    return {
        "name": filename,
        "size_bytes": size,
        "content": clean_text[:_MAX_TEMP_EXTRACT_CHARS],
        "truncated": truncated,
    }


class EphemeralAttachment(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    content: str = Field(default="", max_length=_MAX_TEMP_EXTRACT_CHARS)
    image_data_url: str | None = Field(default=None, max_length=7_500_000)


class MessageTurnRequest(BaseModel):
    query: str = Field(min_length=1, max_length=settings.chat_max_query_chars)
    excluded_doc_uuids: list[uuid.UUID] | None = None
    k_chunks: int = Field(default=8, ge=1, le=30)
    k_nodes: int = Field(default=5, ge=1, le=20)
    search_mode: Literal["hybrid", "vector", "keyword"] = "hybrid"
    use_graph: bool = True
    use_tools: bool = True
    mode: Literal["managed", "byok"] = "managed"
    model: str | None = None
    effort: Literal["low", "medium", "high"] = "medium"
    research_mode: Literal["normal", "quick", "web", "deep", "deep_research"] = "quick"
    history: list[dict[str, Any]] | None = None
    base_url: str | None = None
    search_limits: dict[str, int | None] | None = None
    ephemeral_attachments: list[EphemeralAttachment] | None = Field(default=None, max_length=5)
    attached_doc_names: list[str] | None = Field(default=None, max_length=10)


class RewindConversationRequest(BaseModel):
    message_uuid: uuid.UUID
    include_target: bool = True


@app.post("/projects/{project_uuid}/conversations/{convo_uuid}/rewind")
async def rewind_conversation_route(
    project_uuid: uuid.UUID,
    convo_uuid: uuid.UUID,
    body: RewindConversationRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    try:
        res = await rewind_conversation_messages(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid),
            user_uuid=str(user["user_uuid"]),
            message_uuid=str(body.message_uuid),
            include_target=body.include_target,
        )
        await session.commit()
        invalidate_project_cache(str(project_uuid))
        return res
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/projects/{project_uuid}/conversations/{convo_uuid}/messages")
async def post_conversation_message(
    project_uuid: uuid.UUID,
    convo_uuid: uuid.UUID,
    body: MessageTurnRequest,
    user: CurrentUser,
    session: DBSession,
    x_llm_api_key: str | None = Header(default=None),
    x_serp_api_key: SerpApiKeyHeader = None,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    if not query_rate_limiter.allow(str(user["user_uuid"])):
        raise HTTPException(429, "Rate limit exceeded for conversation messages")
    try:
        await get_accessible_conversation(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid),
            user_uuid=str(user["user_uuid"]),
        )
        res = await run_agentic_turn(
            session=session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
            query=body.query,
            convo_uuid=str(convo_uuid),
            excluded_docs=[str(d) for d in (body.excluded_doc_uuids or [])] or None,
            k_chunks=body.k_chunks,
            k_nodes=body.k_nodes,
            search_mode=body.search_mode,
            use_graph=body.use_graph,
            use_tools=body.use_tools,
            generate_answer=True,
            mode=body.mode,
            model=body.model,
            effort=body.effort,
            research_mode=body.research_mode,
            byok_api_key=x_llm_api_key,
            serp_api_key=x_serp_api_key,
            base_url=body.base_url,
            history=body.history,
            search_limits_override=body.search_limits,
            ephemeral_attachments=[a.model_dump() for a in body.ephemeral_attachments]
            if body.ephemeral_attachments
            else None,
            attached_doc_names=body.attached_doc_names,
        )
        await session.commit()
        return res
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


def _format_sse_frame(kind: str, payload: Any) -> str:
    if kind == "keepalive":
        return ": keepalive\n\n"
    return f"event: {kind}\ndata: {json.dumps(payload, default=str)}\n\n"


@app.post("/projects/{project_uuid}/conversations/{convo_uuid}/messages/stream")
async def stream_conversation_message(
    project_uuid: uuid.UUID,
    convo_uuid: uuid.UUID,
    body: MessageTurnRequest,
    user: CurrentUser,
    session: DBSession,
    x_llm_api_key: str | None = Header(default=None),
    x_serp_api_key: SerpApiKeyHeader = None,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    if not query_rate_limiter.allow(str(user["user_uuid"])):
        raise HTTPException(429, "Rate limit exceeded for conversation messages")
    try:
        await get_accessible_conversation(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid),
            user_uuid=str(user["user_uuid"]),
        )
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)

    use_detached_db = get_session not in app.dependency_overrides and hasattr(session, "execute")
    pre_human_uuid: str | None = None
    pre_ai_uuid: str | None = None
    if use_detached_db:
        try:
            await assert_conversation_within_window_limit(session, str(convo_uuid))
            source_scope, _, _ = await compute_source_scope(
                session,
                project_uuid=str(project_uuid),
                convo_uuid=str(convo_uuid),
                request_excluded_docs=[str(d) for d in (body.excluded_doc_uuids or [])] or None,
            )
            pre_human_uuid, pre_ai_uuid = await _insert_turn_messages(
                session,
                convo_uuid=str(convo_uuid),
                user_uuid=str(user["user_uuid"]),
                user_query=body.query.strip(),
                mode=body.mode,
                model=(body.model or "").strip() or settings.chat_model,
                source_scope=source_scope,
                ai_status="streaming",
            )
            await session.commit()
            # Release the request-scoped DB connection immediately so StreamingResponse never
            # pins a QueuePool connection across a long-running SSE stream.
            if hasattr(session, "close"):
                await session.close()
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            _raise_domain_http_error(exc)

    turn_id = pre_ai_uuid or str(uuid.uuid4())
    handle = chat_turn_manager.register(
        turn_id=turn_id,
        project_uuid=str(project_uuid),
        convo_uuid=str(convo_uuid),
        user_uuid=str(user["user_uuid"]),
        human_message_uuid=pre_human_uuid,
    )

    async def _on_trace(step: dict[str, Any]) -> None:
        chat_turn_manager.publish_trace(turn_id, step)

    async def _run_turn() -> None:
        async def _execute_with_session(active_session: AsyncSession) -> None:
            try:
                turn_kwargs: dict[str, Any] = {
                    "session": active_session,
                    "project_uuid": str(project_uuid),
                    "user_uuid": str(user["user_uuid"]),
                    "query": body.query,
                    "convo_uuid": str(convo_uuid),
                    "excluded_docs": [str(d) for d in (body.excluded_doc_uuids or [])] or None,
                    "k_chunks": body.k_chunks,
                    "k_nodes": body.k_nodes,
                    "search_mode": body.search_mode,
                    "use_graph": body.use_graph,
                    "use_tools": body.use_tools,
                    "generate_answer": True,
                    "mode": body.mode,
                    "model": body.model,
                    "effort": body.effort,
                    "research_mode": body.research_mode,
                    "byok_api_key": x_llm_api_key,
                    "serp_api_key": x_serp_api_key,
                    "base_url": body.base_url,
                    "history": body.history,
                    "search_limits_override": body.search_limits,
                    "ephemeral_attachments": [a.model_dump() for a in body.ephemeral_attachments]
                    if body.ephemeral_attachments
                    else None,
                    "attached_doc_names": body.attached_doc_names,
                    "on_trace": _on_trace,
                }
                if pre_human_uuid and pre_ai_uuid:
                    turn_kwargs["existing_human_message_uuid"] = pre_human_uuid
                    turn_kwargs["existing_ai_message_uuid"] = pre_ai_uuid
                res = await run_agentic_turn(**turn_kwargs)
                await active_session.commit()
                chat_turn_manager.finish_done(turn_id, res)
            except asyncio.CancelledError:
                try:
                    await asyncio.shield(active_session.commit())
                except Exception:  # noqa: BLE001
                    try:
                        await asyncio.shield(active_session.rollback())
                    except Exception as rb_exc:  # noqa: BLE001
                        logging.getLogger(__name__).debug("Chat turn rollback failed: %s", rb_exc)
                if use_detached_db and pre_ai_uuid:
                    try:
                        async with SessionLocal() as cancel_sess:
                            await _finalize_ai_message(
                                cancel_sess,
                                message_uuid=pre_ai_uuid,
                                status="cancelled",
                                content="Response stopped by user.",
                                error="Cancelled by user",
                            )
                            await cancel_sess.commit()
                    except Exception as c_exc:  # noqa: BLE001
                        logging.getLogger(__name__).warning("Could not persist cancelled chat turn: %s", scrub_secrets(str(c_exc)))
                chat_turn_manager.finish_cancelled(turn_id)
                return
            except Exception as exc:
                await active_session.rollback()
                if use_detached_db and pre_ai_uuid:
                    try:
                        async with SessionLocal() as fail_sess:
                            await _finalize_ai_message(
                                fail_sess,
                                message_uuid=pre_ai_uuid,
                                status="failed",
                                error=str(exc),
                            )
                            await fail_sess.commit()
                    except Exception as f_exc:  # noqa: BLE001
                        logging.getLogger(__name__).warning("Could not persist failed chat turn: %s", scrub_secrets(str(f_exc)))
                http_exc = _http_error_for_domain_exc(exc)
                if http_exc is not None:
                    chat_turn_manager.finish_error(
                        turn_id,
                        {
                            "status": http_exc.status_code,
                            "detail": http_exc.detail,
                            "headers": dict(http_exc.headers or {}),
                        },
                    )
                else:
                    logging.getLogger(__name__).exception("Unhandled error in chat stream")
                    chat_turn_manager.finish_error(
                        turn_id,
                        {
                            "status": 500,
                            "detail": {
                                "code": "INTERNAL_ERROR",
                                "message": "Unexpected error generating response.",
                            },
                            "headers": {},
                        },
                    )

        if use_detached_db:
            async with SessionLocal() as bg_session:
                await _execute_with_session(bg_session)
        else:
            await _execute_with_session(session)

    handle.task = asyncio.create_task(_run_turn())

    async def _event_stream():
        # Disconnecting the SSE client only unsubscribes — NEVER cancels `handle.task`.
        async for kind, payload in chat_turn_manager.stream_events(handle):
            yield _format_sse_frame(kind, payload)

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/projects/{project_uuid}/conversations/{convo_uuid}/messages/{message_uuid}/stream")
async def resume_conversation_message_stream(
    project_uuid: uuid.UUID,
    convo_uuid: uuid.UUID,
    message_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    """Re-attach to an in-flight chat turn after a page refresh (or return final DB state if already completed)."""
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    try:
        await get_accessible_conversation(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid),
            user_uuid=str(user["user_uuid"]),
        )
    except Exception as exc:  # noqa: BLE001
        _raise_domain_http_error(exc)

    # Release the request-scoped DB connection before returning StreamingResponse so
    # reconnecting SSE clients hold zero QueuePool connections while waiting for events.
    if hasattr(session, "close"):
        await session.close()

    msg_id = str(message_uuid)
    handle = chat_turn_manager.get(msg_id)
    if handle is not None and handle.project_uuid == str(project_uuid) and handle.convo_uuid == str(convo_uuid):
        async def _live_stream():
            async for kind, payload in chat_turn_manager.stream_events(handle):
                yield _format_sse_frame(kind, payload)

        return StreamingResponse(
            _live_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
            },
        )

    # Not in local process memory (already finished or running on another replica): read DB state
    async def _db_fallback_stream():
        for _ in range(30):
            async with SessionLocal() as poll_sess:
                detail = await get_conversation_detail(
                    poll_sess,
                    project_uuid=str(project_uuid),
                    convo_uuid=str(convo_uuid),
                    user_uuid=str(user["user_uuid"]),
                )
            matched = next((m for m in detail.get("messages", []) if str(m["message_uuid"]) == msg_id), None)
            if matched is None:
                yield _format_sse_frame(
                    "error",
                    {"status": 404, "detail": "Message not found", "headers": {}},
                )
                return
            st = matched.get("status")
            if st == "answered":
                yield _format_sse_frame(
                    "done",
                    {
                        "answer": matched.get("content") or "",
                        "message_uuid": msg_id,
                        "convo_uuid": str(convo_uuid),
                        "conversation_title": detail.get("title"),
                        "citation_details": matched.get("citations") or [],
                        "trace_steps": [],
                        "metrics": {
                            "input_tokens": matched.get("input_tokens") or 0,
                            "output_tokens": matched.get("output_tokens") or 0,
                        },
                    },
                )
                return
            if st == "cancelled":
                yield _format_sse_frame(
                    "cancelled",
                    {
                        "message_uuid": msg_id,
                        "convo_uuid": str(convo_uuid),
                        "message": matched.get("content") or "Response stopped by user.",
                        "trace_steps": [],
                    },
                )
                return
            if st == "failed":
                yield _format_sse_frame(
                    "error",
                    {
                        "status": 500,
                        "detail": matched.get("error") or "Response generation failed.",
                        "headers": {},
                    },
                )
                return
            yield ": keepalive\n\n"
            await asyncio.sleep(2.0)
        yield _format_sse_frame(
            "error",
            {
                "status": 504,
                "detail": {"code": "TURN_INTERRUPTED", "message": "Timed out waiting for response stream to finish."},
                "headers": {},
            },
        )

    return StreamingResponse(
        _db_fallback_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/projects/{project_uuid}/conversations/{convo_uuid}/messages/{message_uuid}/cancel")
async def cancel_conversation_message(
    project_uuid: uuid.UUID,
    convo_uuid: uuid.UUID,
    message_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    """Explicitly stop an in-flight chat response (triggered by the Stop Response button)."""
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    try:
        await get_accessible_conversation(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid),
            user_uuid=str(user["user_uuid"]),
        )
    except Exception as exc:  # noqa: BLE001
        _raise_domain_http_error(exc)

    msg_id = str(message_uuid)
    handle = chat_turn_manager.cancel(
        msg_id,
        project_uuid=str(project_uuid),
        convo_uuid=str(convo_uuid),
        user_uuid=str(user["user_uuid"]),
    )
    if hasattr(session, "execute"):
        try:
            await session.execute(
                text(
                    """
                    UPDATE messages
                    SET status = 'cancelled',
                        content = CASE WHEN COALESCE(content, '') = '' THEN 'Response stopped by user.' ELSE content END,
                        error = 'Cancelled by user',
                        updated_at = now()
                    WHERE message_uuid = :m AND convo_uuid = :c AND status IN ('pending', 'streaming')
                    """
                ),
                {"m": msg_id, "c": str(convo_uuid)},
            )
            await session.commit()
        except Exception as exc:
            await session.rollback()
            logger.warning("Failed to persist message cancellation for %s: %s", msg_id, scrub_secrets(str(exc)))
            raise HTTPException(status_code=500, detail="Failed to cancel message in database") from exc
    return {
        "cancelled": True,
        "message_uuid": msg_id,
        "was_running": handle is not None,
    }


class CompactConversationRequest(BaseModel):
    mode: Literal["managed", "byok"] = "managed"
    model: str | None = None
    base_url: str | None = None
    force: bool = True


@app.post("/projects/{project_uuid}/conversations/{convo_uuid}/compact")
async def compact_project_conversation(
    project_uuid: uuid.UUID,
    convo_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    body: CompactConversationRequest | None = None,
    x_llm_api_key: str | None = Header(default=None),
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    req = body or CompactConversationRequest()
    try:
        await get_accessible_conversation(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid),
            user_uuid=str(user["user_uuid"]),
        )
        res = await compact_conversation(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid),
            user_uuid=str(user["user_uuid"]),
            model=req.model,
            mode=req.mode,
            byok_api_key=x_llm_api_key,
            base_url=req.base_url,
            force=req.force,
        )
        await session.commit()
        return res
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.get("/projects/{project_uuid}/conversations/{convo_uuid}/messages/{message_uuid}/export")
async def export_conversation_message(
    project_uuid: uuid.UUID,
    convo_uuid: uuid.UUID,
    message_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    fmt: Annotated[ExportFormat, Query(alias="format")] = "pdf",
):
    """Download one answered agent message as PDF or DOCX (rendered on demand, not stored)."""
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    try:
        detail = await get_conversation_detail(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid),
            user_uuid=str(user["user_uuid"]),
        )
        export = build_message_export(detail, str(message_uuid))
        if hasattr(session, "execute"):
            await consume_global_resource(
                session,
                kind="doc_export",
                amount=1,
                cap=settings.global_daily_exports,
                cost_micros=usd_to_micros(settings.cost_per_export_usd),
            )
            await session.commit()
    except MessageNotExportableError as exc:
        raise HTTPException(409, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)

    renderer = render_pdf if fmt == "pdf" else render_docx
    content = await asyncio.to_thread(renderer, export)
    return Response(
        content=content,
        media_type=MEDIA_TYPES[fmt],
        headers={"Content-Disposition": f'attachment; filename="{export_filename(export.title, fmt)}"'},
    )


def _has_background_worker() -> bool:
    return bool(settings.run_local_workers or settings.queue_dispatcher == "cloudrun")


# ---------------------------------------------------------------------------
# Deep Research v2 Routes (Plan 2 Task 10)
# ---------------------------------------------------------------------------

_RESEARCH_SSE_POLL_SECONDS = 1.0
_TERMINAL_RESEARCH_STATUSES = frozenset({"completed", "failed", "cancelled"})


class CreateResearchRunV2Request(BaseModel):
    question: str = Field(min_length=1, max_length=settings.chat_max_query_chars)
    convo_uuid: uuid.UUID | None = None
    model_set: Literal["nvidia", "gemini"]
    mode: Literal["managed", "byok"] = "managed"
    web_enabled: bool = False
    excluded_doc_uuids: list[uuid.UUID] | None = None
    model: str | None = None
    base_url: str | None = None


class ResumeResearchKeysRequest(BaseModel):
    model: str | None = None
    base_url: str | None = None


async def _poll_research_events_and_status(
    run_uuid: str,
    *,
    after_id: int,
) -> tuple[list[dict[str, Any]], str]:
    async with SessionLocal() as poll_session:
        ev_rows = await read_research_events(poll_session, run_uuid=run_uuid, after_id=after_id)
        status = (
            await poll_session.execute(
                text("SELECT status FROM research_runs WHERE run_uuid = CAST(:r AS uuid)"),
                {"r": run_uuid},
            )
        ).scalar_one_or_none()
        return ev_rows, str(status) if status is not None else "not_found"


def _raise_research_route_error(exc: Exception) -> NoReturn:
    if isinstance(exc, ResearchQuotaError):
        raise exc
    if isinstance(exc, (LookupError, PermissionError)):
        raise HTTPException(status_code=404, detail="Research run not found") from exc
    _raise_domain_http_error(exc)


def _uses_ephemeral_keys(
    mode: str,
    *,
    byok_api_key: str | None,
    serp_api_key: str | None,
) -> bool:
    return mode == "byok" or bool((byok_api_key or "").strip() or (serp_api_key or "").strip())


@app.get("/projects/{project_uuid}/research/runs")
async def get_project_research_runs(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    convo_uuid: uuid.UUID | None = Query(default=None),
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    return await list_research_runs(
        session,
        project_uuid=str(project_uuid),
        user_uuid=str(user["user_uuid"]),
        convo_uuid=str(convo_uuid) if convo_uuid else None,
    )


@app.post("/projects/{project_uuid}/research/runs", status_code=201)
async def create_project_research_run(
    project_uuid: uuid.UUID,
    body: CreateResearchRunV2Request,
    user: CurrentUser,
    session: DBSession,
    x_llm_api_key: str | None = Header(default=None),
    x_serp_api_key: SerpApiKeyHeader = None,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    ephemeral = _uses_ephemeral_keys(
        body.mode, byok_api_key=x_llm_api_key, serp_api_key=x_serp_api_key
    )
    try:
        run = await create_run(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
            convo_uuid=str(body.convo_uuid) if body.convo_uuid else None,
            question=body.question,
            model_set=body.model_set,
            mode=body.mode,
            web_enabled=body.web_enabled,
            excluded_docs=[str(d) for d in (body.excluded_doc_uuids or [])] or None,
            byok_model=body.model,
            byok_api_key=x_llm_api_key,
            base_url=body.base_url,
            serp_api_key=x_serp_api_key,
            dispatch=not ephemeral,
        )
        await session.commit()
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_research_route_error(exc)

    if ephemeral:
        detached_research_runner.launch(
            str(run["run_uuid"]),
            resume=None,
            keys={
                "byok_model": body.model,
                "byok_api_key": x_llm_api_key,
                "base_url": body.base_url,
                "serp_api_key": x_serp_api_key,
            },
        )
    return run


@app.get("/projects/{project_uuid}/research/runs/{run_uuid}")
async def read_project_research_run(
    project_uuid: uuid.UUID,
    run_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    try:
        run = await get_research_run(
            session, run_uuid=str(run_uuid), user_uuid=str(user["user_uuid"])
        )
        if str(run.get("project_uuid") or "") != str(project_uuid):
            raise LookupError("Research run not found in project")
        return run
    except Exception as exc:  # noqa: BLE001
        _raise_research_route_error(exc)


@app.post("/projects/{project_uuid}/research/runs/{run_uuid}/respond", status_code=202)
async def respond_to_research_run(
    project_uuid: uuid.UUID,
    run_uuid: uuid.UUID,
    payload: dict[str, Any],
    user: CurrentUser,
    session: DBSession,
    x_llm_api_key: str | None = Header(default=None),
    x_serp_api_key: SerpApiKeyHeader = None,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    byok_model = payload.get("model") if isinstance(payload.get("model"), str) else None
    base_url = payload.get("base_url") if isinstance(payload.get("base_url"), str) else None
    has_header_keys = bool((x_llm_api_key or "").strip() or (x_serp_api_key or "").strip())
    try:
        run = await respond_research_run(
            session,
            run_uuid=str(run_uuid),
            user_uuid=str(user["user_uuid"]),
            payload=payload,
            byok_model=byok_model,
            byok_api_key=x_llm_api_key,
            base_url=base_url,
            serp_api_key=x_serp_api_key,
            dispatch=not has_header_keys,
        )
        if str(run.get("project_uuid") or "") != str(project_uuid):
            raise LookupError("Research run not found in project")
        await session.commit()
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_research_route_error(exc)

    if has_header_keys and run.get("status") != "paused":
        detached_research_runner.launch(
            str(run_uuid),
            resume=payload,
            keys={
                "byok_model": byok_model,
                "byok_api_key": x_llm_api_key,
                "base_url": base_url,
                "serp_api_key": x_serp_api_key,
            },
        )
    return run


@app.post("/projects/{project_uuid}/research/runs/{run_uuid}/keys", status_code=202)
async def resume_research_run_keys(
    project_uuid: uuid.UUID,
    run_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    body: ResumeResearchKeysRequest | None = None,
    x_llm_api_key: str | None = Header(default=None),
    x_serp_api_key: SerpApiKeyHeader = None,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    byok_model = body.model if body is not None else None
    base_url = body.base_url if body is not None else None
    try:
        run = await respond_research_run(
            session,
            run_uuid=str(run_uuid),
            user_uuid=str(user["user_uuid"]),
            payload={},
            byok_model=byok_model,
            byok_api_key=x_llm_api_key,
            base_url=base_url,
            serp_api_key=x_serp_api_key,
            dispatch=False,
            expected_interrupt="keys_required",
        )
        if str(run.get("project_uuid") or "") != str(project_uuid):
            raise LookupError("Research run not found in project")
        await session.commit()
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_research_route_error(exc)

    detached_research_runner.launch(
        str(run_uuid),
        resume=None,
        keys={
            "byok_model": byok_model,
            "byok_api_key": x_llm_api_key,
            "base_url": base_url,
            "serp_api_key": x_serp_api_key,
        },
    )
    return run


@app.post("/projects/{project_uuid}/research/runs/{run_uuid}/stop", status_code=202)
async def stop_project_research_run(
    project_uuid: uuid.UUID,
    run_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    try:
        run = await stop_research_run(
            session, run_uuid=str(run_uuid), user_uuid=str(user["user_uuid"])
        )
        if str(run.get("project_uuid") or "") != str(project_uuid):
            raise LookupError("Research run not found in project")
        await session.commit()
        return run
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_research_route_error(exc)


@app.get("/projects/{project_uuid}/research/runs/{run_uuid}/export")
async def export_research_run_report(
    project_uuid: uuid.UUID,
    run_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    fmt: Annotated[ArtifactExportFormat, Query(alias="format")] = "md",
    variant: Annotated[ExportVariant, Query()] = "clean",
    include_references: Annotated[bool, Query()] = False,
    author: Annotated[str | None, Query(max_length=120)] = None,
    organization: Annotated[str | None, Query(max_length=120)] = None,
    version: Annotated[str | None, Query(max_length=40)] = None,
):
    """Download a completed deep-research report as Plain Text (.txt), Markdown (.md), PDF (.pdf), or Word (.docx)."""
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    is_branded = variant == "audit"
    try:
        run = await get_research_run(
            session, run_uuid=str(run_uuid), user_uuid=str(user["user_uuid"])
        )
        if str(run.get("project_uuid") or "") != str(project_uuid):
            raise LookupError("Research run not found in project")
        export_doc = build_research_report_export(
            run,
            variant=variant,
            include_references=include_references,
            author=author,
            organization=organization,
            version=version,
        )
        if hasattr(session, "execute"):
            await consume_global_resource(
                session,
                kind="doc_export",
                amount=1,
                cap=settings.global_daily_exports,
                cost_micros=usd_to_micros(settings.cost_per_export_usd),
            )
            await session.commit()
    except MessageNotExportableError as exc:
        if hasattr(session, "rollback"):
            await session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_research_route_error(exc)

    if fmt == "md":
        md_title, markdown = build_research_report_markdown(
            run,
            variant=variant,
            include_references=include_references,
            author=author,
            organization=organization,
            version=version,
        )
        return Response(
            content=markdown.encode("utf-8"),
            media_type=MEDIA_TYPES["md"],
            headers={
                "Content-Disposition": f'attachment; filename="{export_filename(md_title, "md", branded=is_branded)}"'
            },
        )
    renderer = render_txt if fmt == "txt" else (render_pdf if fmt == "pdf" else render_docx)
    content = await asyncio.to_thread(renderer, export_doc)
    return Response(
        content=content,
        media_type=MEDIA_TYPES[fmt],
        headers={
            "Content-Disposition": f'attachment; filename="{export_filename(export_doc.title, fmt, branded=is_branded)}"'
        },
    )


@app.get("/projects/{project_uuid}/research/runs/{run_uuid}/events")
async def stream_research_run_events(
    project_uuid: uuid.UUID,
    run_uuid: uuid.UUID,
    request: Request,
    user: CurrentUser,
    session: DBSession,
    after: int = Query(default=0, ge=0),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    try:
        run = await get_research_run(
            session, run_uuid=str(run_uuid), user_uuid=str(user["user_uuid"])
        )
        if str(run.get("project_uuid") or "") != str(project_uuid):
            raise LookupError("Research run not found in project")
    except Exception as exc:  # noqa: BLE001
        _raise_research_route_error(exc)
    finally:
        if hasattr(session, "close"):
            await session.close()

    cursor = int(after)
    if last_event_id is not None:
        try:
            cursor = max(cursor, int(last_event_id.strip()))
        except ValueError:
            pass

    async def _event_stream():
        nonlocal cursor
        while True:
            if await request.is_disconnected():
                break
            ev_rows, run_status = await _poll_research_events_and_status(
                str(run_uuid), after_id=cursor
            )
            for ev in ev_rows:
                eid = int(ev["event_id"])
                cursor = max(cursor, eid)
                created = ev.get("created_at")
                created_iso = created.isoformat() if isinstance(created, datetime) else (str(created) if created is not None else None)
                kind = str(ev["kind"])
                data = json.dumps(
                    {
                        "event_id": eid,
                        "created_at": created_iso,
                        "kind": kind,
                        "payload": ev.get("payload") or {},
                    },
                    default=str,
                )
                yield f"id: {eid}\nevent: {kind}\ndata: {data}\n\n"
            if run_status == "not_found":
                yield _format_sse_frame("error", {"status": 404, "detail": "Research run not found"})
                break
            if run_status in _TERMINAL_RESEARCH_STATUSES:
                break
            await asyncio.sleep(_RESEARCH_SSE_POLL_SECONDS)

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# Knowledge Graph Read, Sync & Chat-to-Decision Proposals (T089, T091)
# ---------------------------------------------------------------------------


@app.get("/projects/{project_uuid}/knowledge-base/stats")
async def read_knowledge_base_stats(project_uuid: uuid.UUID, user: CurrentUser, session: DBSession):
    """Return real Knowledge Graph and corpus stats for `project_uuid`."""
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    p_str = str(project_uuid)
    use_cache = isinstance(session, AsyncSession)
    cache_key = f"kb_stats:{p_str}"
    if use_cache:
        hit, cached = read_response_cache.get(cache_key)
        if hit:
            return cached
    stats = await graph_analytics.get_project_knowledge_base_stats(
        session,
        project_uuid=p_str,
    )
    if use_cache:
        read_response_cache.set(cache_key, stats, ttl=25.0, tags=(project_tag(p_str),))
    return stats


def _format_iso_ts(val: Any) -> str | None:
    if val is None:
        return None
    return val.isoformat() if hasattr(val, "isoformat") else str(val)


@app.get("/projects/{project_uuid}/graph")
async def read_project_graph(project_uuid: uuid.UUID, user: CurrentUser, session: DBSession):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    p_str = str(project_uuid)
    use_cache = isinstance(session, AsyncSession)
    cache_key = f"graph:{p_str}"
    if use_cache:
        hit, cached = read_response_cache.get(cache_key)
        if hit:
            return cached
    node_limit = 500
    edge_limit = 2000
    evidence_limit = 8

    raw_nodes = (
        await session.execute(
            text(
                """
                SELECT n.node_uuid, n.type, n.role, n.layer, n.name, n.summary, n.text, n.aliases, n.status,
                       n.created_at, n.updated_at,
                       coalesce(array_agg(e.doc_uuid) FILTER (WHERE e.doc_uuid IS NOT NULL), '{}') AS doc_uuids,
                       coalesce(array_agg(e.doc_uuid) FILTER (WHERE e.doc_uuid IS NOT NULL AND d.deleted_at IS NULL), '{}') AS active_doc_uuids
                FROM nodes n
                LEFT JOIN node_evidence ne ON ne.node_uuid = n.node_uuid
                LEFT JOIN evidence e ON e.id = ne.evidence_id
                LEFT JOIN documents d ON d.project_uuid = e.project_uuid AND d.doc_uuid = e.doc_uuid
                WHERE n.project_uuid = :p
                GROUP BY n.node_uuid
                ORDER BY n.created_at DESC, n.node_uuid ASC
                """
            ),
            {"p": str(project_uuid)},
        )
    ).mappings().all()

    visible_nodes = []
    for r in raw_nodes:
        docs = [str(d) for d in (r.get("doc_uuids") or []) if d is not None]
        raw_active = r.get("active_doc_uuids")
        active_docs = None if raw_active is None else [str(d) for d in raw_active if d is not None]
        if _is_node_allowed(docs, set(), active_docs):
            visible_nodes.append(r)

    total_nodes = len(visible_nodes)
    returned_rows = visible_nodes[:node_limit]
    if not returned_rows:
        empty_graph = {
            "nodes": [],
            "edges": [],
            "total_nodes": 0,
            "total_edges": 0,
            "truncated": False,
        }
        if use_cache:
            read_response_cache.set(cache_key, empty_graph, ttl=30.0, tags=(project_tag(p_str),))
        return empty_graph

    returned_node_ids = [str(r["node_uuid"]) for r in returned_rows]
    returned_node_set = set(returned_node_ids)

    ev_rows = (
        await session.execute(
            text(
                """
                SELECT ne.node_uuid, e.kind, e.ref, e.doc_uuid, d.filename, e.excerpt
                FROM node_evidence ne
                JOIN evidence e ON e.id = ne.evidence_id
                LEFT JOIN documents d ON d.project_uuid = e.project_uuid AND d.doc_uuid = e.doc_uuid
                WHERE ne.node_uuid = ANY(CAST(:nids AS uuid[]))
                  AND (e.doc_uuid IS NULL OR d.deleted_at IS NULL)
                ORDER BY e.id ASC
                """
            ),
            {"nids": returned_node_ids},
        )
    ).mappings().all()

    source_docs_by_node: dict[str, dict[str, dict[str, str]]] = {nid: {} for nid in returned_node_ids}
    evidence_by_node: dict[str, list[dict[str, Any]]] = {nid: [] for nid in returned_node_ids}
    for ev in ev_rows:
        nid = str(ev["node_uuid"])
        if nid not in evidence_by_node:
            continue
        doc_id = str(ev["doc_uuid"]) if ev.get("doc_uuid") is not None else None
        filename = str(ev["filename"]) if ev.get("filename") is not None else None
        if doc_id is not None and doc_id not in source_docs_by_node[nid]:
            source_docs_by_node[nid][doc_id] = {
                "doc_uuid": doc_id,
                "filename": filename or "",
            }
        if len(evidence_by_node[nid]) < evidence_limit:
            evidence_by_node[nid].append(
                {
                    "kind": str(ev["kind"]),
                    "ref": str(ev["ref"]),
                    "doc_uuid": doc_id,
                    "filename": filename,
                    "excerpt": str(ev["excerpt"]) if ev.get("excerpt") is not None else None,
                }
            )

    edge_rows = (
        await session.execute(
            text(
                """
                SELECT edge_uuid, src_node, dst_node, type, kind, scope, aspects, status
                FROM edges
                WHERE project_uuid = :p
                ORDER BY created_at DESC, edge_uuid ASC
                """
            ),
            {"p": str(project_uuid)},
        )
    ).mappings().all()

    valid_edges = []
    for e in edge_rows:
        src_id = str(e["src_node"])
        dst_id = str(e["dst_node"])
        if src_id not in returned_node_set or dst_id not in returned_node_set or src_id == dst_id:
            continue
        valid_edges.append(
            {
                "edge_uuid": str(e["edge_uuid"]),
                "src_node": src_id,
                "dst_node": dst_id,
                "type": e["type"],
                "kind": e["kind"],
                "scope": e["scope"],
                "aspects": list(e["aspects"] or []),
                "status": e["status"],
            }
        )
    total_edges = len(valid_edges)

    nodes_out = []
    for n in returned_rows:
        nid = str(n["node_uuid"])
        nodes_out.append(
            {
                "node_uuid": nid,
                "type": n["type"],
                "role": n["role"],
                "layer": n["layer"],
                "name": n["name"],
                "summary": n["summary"],
                "text": n["text"],
                "aliases": list(n["aliases"] or []),
                "status": n["status"],
                "created_at": _format_iso_ts(n.get("created_at")),
                "updated_at": _format_iso_ts(n.get("updated_at")),
                "source_docs": sorted(
                    source_docs_by_node[nid].values(),
                    key=lambda d: (d["filename"], d["doc_uuid"]),
                ),
                "evidence": evidence_by_node[nid],
            }
        )

    graph_payload = {
        "nodes": nodes_out,
        "edges": valid_edges[:edge_limit],
        "total_nodes": total_nodes,
        "total_edges": total_edges,
        "truncated": total_nodes > node_limit or total_edges > edge_limit,
    }
    if use_cache:
        read_response_cache.set(cache_key, graph_payload, ttl=30.0, tags=(project_tag(p_str),))
    return graph_payload


@app.post("/projects/{project_uuid}/graph/sync")
async def trigger_graph_sync(project_uuid: uuid.UUID, user: CurrentUser, session: DBSession):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    if not settings.neo4j_enabled:
        return await sync_project_graph_to_postgres(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
        )
    try:
        return await sync_project_to_aura(str(project_uuid))
    except AuraUnavailableError as exc:
        raise HTTPException(503, str(exc)) from exc


class MultiHopGraphRequest(BaseModel):
    seed_node_uuids: list[str] = Field(min_length=1)
    max_hops: int = Field(default=3, ge=1, le=5)
    edge_types: list[str] | None = None
    target_types: list[str] | None = None
    max_nodes: int = Field(default=25, ge=1, le=100)
    max_paths: int = Field(default=20, ge=1, le=50)
    excluded_docs: list[str] | None = None
    backend: Literal["auto", "neo4j", "aura", "postgres"] = "auto"


@app.get("/projects/{project_uuid}/graph/impact/{node_uuid}")
async def read_graph_impact(
    project_uuid: uuid.UUID,
    node_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    direction: Literal["both", "incoming", "outgoing"] = Query(default="both"),
    max_hops: int = Query(default=4, ge=1, le=5),
    backend: Literal["auto", "neo4j", "aura", "postgres"] = Query(default="auto"),
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    try:
        return await graph_analytics.impact_analysis(
            str(project_uuid),
            str(node_uuid),
            direction=direction,
            max_hops=max_hops,
            backend=backend,
        )
    except AuraUnavailableError as exc:
        raise HTTPException(503, str(exc)) from exc


@app.get("/projects/{project_uuid}/graph/lint")
async def read_graph_lint(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    backend: Literal["auto", "neo4j", "aura", "postgres"] = Query(default="auto"),
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    try:
        return await graph_analytics.architecture_lint(
            str(project_uuid),
            backend=backend,
        )
    except AuraUnavailableError as exc:
        raise HTTPException(503, str(exc)) from exc


@app.get("/projects/{project_uuid}/graph/structure")
async def read_graph_structure(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    top_k: int = Query(default=8, ge=1, le=50),
    backend: Literal["auto", "neo4j", "aura", "postgres"] = Query(default="auto"),
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    try:
        return await graph_analytics.structural_importance(
            str(project_uuid),
            top_k=top_k,
            backend=backend,
        )
    except AuraUnavailableError as exc:
        raise HTTPException(503, str(exc)) from exc


@app.post("/projects/{project_uuid}/graph/multi-hop")
async def read_graph_multi_hop(
    project_uuid: uuid.UUID,
    body: MultiHopGraphRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    try:
        return await graph_analytics.multi_hop_reasoning(
            str(project_uuid),
            body.seed_node_uuids,
            excluded_docs=body.excluded_docs,
            max_hops=body.max_hops,
            edge_types=body.edge_types,
            target_types=body.target_types,
            max_nodes=body.max_nodes,
            max_paths=body.max_paths,
            backend=body.backend,
        )
    except AuraUnavailableError as exc:
        raise HTTPException(503, str(exc)) from exc


class GraphProposalRequest(BaseModel):
    convo_uuid: uuid.UUID
    transcript_text: str = Field(min_length=1)
    model: str | None = None


@app.post("/projects/{project_uuid}/graph/proposals")
async def create_graph_proposals(
    project_uuid: uuid.UUID,
    body: GraphProposalRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    quota_ev: str | None = None
    try:
        quota_ev = await check_and_consume_quota(
            session,
            user_uuid=str(user["user_uuid"]),
            project_uuid=str(project_uuid),
            kind="llm_call",
            amount=1,
        )
        res = await propose_from_conversation(
            project_uuid=str(project_uuid),
            convo_uuid=str(body.convo_uuid),
            transcript_text=body.transcript_text,
            model=body.model,
        )
        await session.commit()
        return res
    except Exception as exc:  # noqa: BLE001
        if quota_ev is not None:
            await refund_usage_event(session, quota_ev)
        await session.rollback()
        _raise_domain_http_error(exc)


class ApproveProposalRequest(BaseModel):
    convo_uuid: uuid.UUID | None = None
    message_uuid: uuid.UUID | None = None
    nodes: list[dict[str, Any]] = Field(default_factory=list)
    edges: list[dict[str, Any]] = Field(default_factory=list)


@app.post("/projects/{project_uuid}/graph/proposals/approve")
async def approve_proposals(
    project_uuid: uuid.UUID,
    body: ApproveProposalRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    return await approve_graph_proposal(
        project_uuid=str(project_uuid),
        user_uuid=str(user["user_uuid"]),
        convo_uuid=str(body.convo_uuid) if body.convo_uuid else None,
        message_uuid=str(body.message_uuid) if body.message_uuid else None,
        nodes=body.nodes,
        edges=body.edges,
    )


@app.get("/projects/{project_uuid}/graph/proposals")
async def list_graph_proposals_route(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    status: Literal["pending", "approved", "dismissed", "all"] = "pending",
    limit: int = 50,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    proposals = await list_pending_proposals(
        session,
        project_uuid=str(project_uuid),
        status=status,
        limit=limit,
    )
    return {"project_uuid": str(project_uuid), "proposals": proposals, "count": len(proposals)}


class ResolveGraphProposalRequest(BaseModel):
    decision: Literal["approve", "dismiss"]


@app.post("/projects/{project_uuid}/graph/proposals/{proposal_uuid}/resolve")
async def resolve_graph_proposal_route(
    project_uuid: uuid.UUID,
    proposal_uuid: uuid.UUID,
    body: ResolveGraphProposalRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    try:
        return await resolve_pending_proposal(
            session,
            project_uuid=str(project_uuid),
            proposal_uuid=str(proposal_uuid),
            user_uuid=str(user["user_uuid"]),
            decision=body.decision,
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


class TriggerGraphGardenRequest(BaseModel):
    dry_run: bool | None = None
    force: bool = False
    inline: bool = False


@app.get("/projects/{project_uuid}/graph/garden/status")
async def get_graph_garden_status_route(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    return await get_graph_garden_status(session, project_uuid=str(project_uuid))


@app.post("/projects/{project_uuid}/graph/garden")
async def trigger_graph_garden_route(
    project_uuid: uuid.UUID,
    body: TriggerGraphGardenRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    try:
        if body.inline or not _has_background_worker():
            return await run_graph_garden_sweep(
                session,
                project_uuid=str(project_uuid),
                dry_run=body.dry_run,
                force=body.force,
            )
        job_id = await enqueue_job(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
            job_type="graph_garden",
            payload={
                "project_uuid": str(project_uuid),
                "dry_run": body.dry_run,
                "force": body.force,
            },
            idempotency_key=f"garden:manual:{project_uuid}:{uuid.uuid4().hex[:8]}",
        )
        await session.commit()
        await trigger_worker()
        return {"queued": True, "job_id": str(job_id or "")}
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/internal/cron/graph-garden")
async def cron_enqueue_graph_garden_route(
    session: DBSession,
    x_garden_secret: str | None = Header(default=None, alias="X-Garden-Secret"),
    x_cloudscheduler: str | None = Header(default=None, alias="X-CloudScheduler"),
):
    expected = (settings.garden_cron_secret or "").strip()
    if expected:
        if (x_garden_secret or "").strip() != expected:
            raise HTTPException(status_code=403, detail="Invalid garden cron secret")
    elif not x_cloudscheduler:
        raise HTTPException(status_code=403, detail="Cloud Scheduler header or GARDEN_CRON_SECRET required")

    enqueued = await enqueue_due_garden_jobs(session, dry_run=settings.garden_dry_run)
    await session.commit()
    if enqueued:
        await trigger_worker()
    return {"enqueued": enqueued, "count": len(enqueued)}


# ---------------------------------------------------------------------------
# Versioned Artifacts (T099)
# ---------------------------------------------------------------------------


class GenerateArtifactRequest(BaseModel):
    prompt: str = ""
    instructions: str = ""
    title: str | None = None
    format: str = "md"
    preferred_format: str | None = None
    artifact_type: str = "document"
    convo_uuid: uuid.UUID | None = None
    artifact_uuid: uuid.UUID | None = None
    mode: Literal["managed", "byok"] = "managed"
    model: str | None = None
    base_url: str | None = None
    background: bool = False


@app.post("/projects/{project_uuid}/artifacts")
async def create_or_update_artifact(
    project_uuid: uuid.UUID,
    body: GenerateArtifactRequest,
    user: CurrentUser,
    session: DBSession,
    x_llm_api_key: str | None = Header(default=None),
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    effective_prompt = (body.prompt or "").strip() or (body.instructions or "").strip()
    explicit_title = (body.title or "").strip() or None
    if not effective_prompt and not explicit_title:
        raise HTTPException(400, "Provide a prompt or title to generate a document")
    resolved_title = derive_artifact_title(effective_prompt, explicit_title)
    raw_format = (
        body.preferred_format
        if (body.preferred_format and (not body.format or body.format == "md"))
        else body.format
    )
    try:
        resolved_format = normalize_artifact_format(raw_format)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    if body.background:
        try:
            has_secret = bool((x_llm_api_key or "").strip())
            use_queue_worker = (not has_secret) and body.mode == "managed" and _has_background_worker()
            job_payload = {
                "artifact_type": body.artifact_type,
                "title": resolved_title,
                "prompt": effective_prompt,
                "instructions": effective_prompt,
                "format": resolved_format,
                "preferred_format": resolved_format,
                "convo_uuid": str(body.convo_uuid) if body.convo_uuid else None,
                "artifact_uuid": str(body.artifact_uuid) if body.artifact_uuid else None,
                "model": body.model,
                "base_url": body.base_url,
            }
            job_id = await enqueue_job(
                session,
                project_uuid=str(project_uuid),
                user_uuid=str(user["user_uuid"]),
                job_type="artifact",
                payload=job_payload,
                initial_status="queued" if use_queue_worker else "running",
                locked_by=None if use_queue_worker else "api-detached",
                stage="queued" if use_queue_worker else "synthesizing",
            )
            await session.commit()
            if use_queue_worker:
                await trigger_worker()
            elif job_id:
                launch_detached_artifact_job(
                    job_id=job_id,
                    project_uuid=str(project_uuid),
                    user_uuid=str(user["user_uuid"]),
                    artifact_type=body.artifact_type,
                    title=resolved_title,
                    instructions=effective_prompt,
                    preferred_format=resolved_format,
                    convo_uuid=str(body.convo_uuid) if body.convo_uuid else None,
                    artifact_uuid=str(body.artifact_uuid) if body.artifact_uuid else None,
                    mode=body.mode,
                    byok_api_key=x_llm_api_key,
                    base_url=body.base_url,
                    model=body.model,
                )
            return JSONResponse(
                status_code=202,
                content={
                    "queued": True,
                    "job_id": job_id,
                    "status": "queued" if use_queue_worker else "running",
                    "title": resolved_title,
                    "type": body.artifact_type,
                    "format": resolved_format,
                    "preferred_format": resolved_format,
                },
            )
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            _raise_domain_http_error(exc)

    try:
        art = await generate_project_artifact(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
            artifact_type=body.artifact_type,
            title=resolved_title,
            instructions=effective_prompt,
            preferred_format=resolved_format,
            convo_uuid=str(body.convo_uuid) if body.convo_uuid else None,
            artifact_uuid=str(body.artifact_uuid) if body.artifact_uuid else None,
            mode=body.mode,
            byok_api_key=x_llm_api_key,
            base_url=body.base_url,
            model=body.model,
        )
        await session.commit()
        return art
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.get("/projects/{project_uuid}/artifacts")
async def list_artifacts(project_uuid: uuid.UUID, user: CurrentUser, session: DBSession):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    p_str = str(project_uuid)
    use_cache = isinstance(session, AsyncSession)
    cache_key = f"artifacts:{p_str}"
    if use_cache:
        hit, cached = read_response_cache.get(cache_key)
        if hit:
            return cached
    items = await list_project_artifacts(session, project_uuid=p_str)
    if use_cache:
        read_response_cache.set(cache_key, items, ttl=25.0, tags=(project_tag(p_str),))
    return items


@app.get("/projects/{project_uuid}/artifacts/{artifact_uuid}")
async def read_artifact(
    project_uuid: uuid.UUID,
    artifact_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    try:
        return await get_artifact_detail(
            session,
            project_uuid=str(project_uuid),
            artifact_uuid=str(artifact_uuid),
        )
    except Exception as exc:  # noqa: BLE001
        _raise_domain_http_error(exc)


@app.delete("/projects/{project_uuid}/artifacts/{artifact_uuid}")
async def remove_artifact(
    project_uuid: uuid.UUID,
    artifact_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    try:
        res = await delete_project_artifact(
            session,
            project_uuid=str(project_uuid),
            artifact_uuid=str(artifact_uuid),
        )
        await session.commit()
        return res
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.get("/projects/{project_uuid}/artifacts/{artifact_uuid}/export")
async def export_artifact(
    project_uuid: uuid.UUID,
    artifact_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    fmt: Annotated[ArtifactExportFormat, Query(alias="format")] = "md",
):
    """Install / download an artifact locally as Plain Text (.txt), Markdown (.md), PDF (.pdf), or Word (.docx)."""
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    try:
        detail = await get_artifact_detail(
            session,
            project_uuid=str(project_uuid),
            artifact_uuid=str(artifact_uuid),
        )
        if hasattr(session, "execute"):
            await consume_global_resource(
                session,
                kind="doc_export",
                amount=1,
                cap=settings.global_daily_exports,
                cost_micros=usd_to_micros(settings.cost_per_export_usd),
            )
            await session.commit()
        if fmt == "md":
            versions = list(detail.get("versions") or [])
            content_str = str(versions[0].get("content") if versions else "")
            title = str(detail.get("title") or "document")
            fname = export_filename(title, "md", branded=False)
            return Response(
                content=content_str.encode("utf-8"),
                media_type=MEDIA_TYPES["md"],
                headers={"Content-Disposition": f'attachment; filename="{fname}"'},
            )
        export_doc = build_artifact_export(detail)
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)

    if fmt == "txt":
        content = await asyncio.to_thread(render_txt, export_doc)
    elif fmt == "pdf":
        content = await asyncio.to_thread(render_pdf, export_doc)
    else:
        content = await asyncio.to_thread(render_docx, export_doc)
    return Response(
        content=content,
        media_type=MEDIA_TYPES[fmt],
        headers={
            "Content-Disposition": f'attachment; filename="{export_filename(export_doc.title, fmt, branded=False)}"'
        },
    )


@app.post("/projects/{project_uuid}/artifacts/{artifact_uuid}/add-to-kb")
async def promote_artifact_to_kb(
    project_uuid: uuid.UUID,
    artifact_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    """Promote an artifact into the project's Knowledge Base (`documents` + `chunks` Vector RAG)."""
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    try:
        doc = await add_artifact_to_knowledge_base(
            session,
            project_uuid=str(project_uuid),
            artifact_uuid=str(artifact_uuid),
            user_uuid=str(user["user_uuid"]),
        )
        await session.commit()
        return doc
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


# ---------------------------------------------------------------------------
# Project State Vault (Export, Import & Preset Generator Prompt — kc.vault.v1)
# ---------------------------------------------------------------------------


class VaultExportRequest(BaseModel):
    include_ai_synthesis: bool = True
    include_research: bool = True
    include_conversations: bool = False
    mode: Literal["managed", "byok"] = "managed"
    model: str | None = Field(default=None, max_length=120)
    base_url: str | None = Field(default=None, max_length=500)


def _sanitize_vault_result(raw_result: Any) -> dict[str, Any] | None:
    if not isinstance(raw_result, dict):
        return None
    return {k: v for k, v in raw_result.items() if k != "storage_path"}


def _serialize_vault_job(row: dict[str, Any], job_type: str) -> dict[str, Any]:
    raw_payload = row.get("payload")
    if isinstance(raw_payload, str):
        try:
            raw_payload = json.loads(raw_payload)
        except ValueError:
            raw_payload = {}
    payload = raw_payload if isinstance(raw_payload, dict) else {}
    status = str(row.get("status") or "queued")
    stage = str(row.get("stage") or "queued")
    pct, label = stage_progress(job_type, stage, status)
    out: dict[str, Any] = {
        "job_id": str(row["job_id"]),
        "project_uuid": str(row["project_uuid"]),
        "type": job_type,
        "status": status,
        "stage": stage,
        "stage_label": label,
        "progress": pct,
        "error": row.get("error"),
        "result": _sanitize_vault_result(payload.get("result")),
        "created_at": _format_iso_ts(row.get("created_at")),
        "started_at": _format_iso_ts(row.get("started_at")),
        "finished_at": _format_iso_ts(row.get("finished_at")),
    }
    if job_type == "vault_export":
        out["include_ai_synthesis"] = bool(payload.get("include_ai_synthesis", True))
    return out


@app.get("/vault/generator-prompt")
async def get_vault_generator_prompt(user: CurrentUser):
    """Return the preset prompt instructing external LLMs / coding agents to build a CosmoGraph vault."""
    _ = user
    return {
        "schema": VAULT_SCHEMA_VERSION,
        "title": "CosmoGraph Vault Generator Prompt",
        "prompt": VAULT_GENERATOR_PROMPT,
    }


@app.post("/projects/{project_uuid}/exports/vault", status_code=202)
async def start_project_vault_export(
    project_uuid: uuid.UUID,
    body: VaultExportRequest,
    user: CurrentUser,
    session: DBSession,
    x_llm_api_key: str | None = Header(default=None),
):
    """Start an asynchronous Project State Vault `.zip` export job with staged progress tracking."""
    await _ensure_member(
        session,
        project_uuid=project_uuid,
        user_uuid=str(user["user_uuid"]),
        require_write=bool(body.include_ai_synthesis),
    )
    clean_byok = (x_llm_api_key or "").strip() or None
    if body.mode == "byok" and body.include_ai_synthesis and not clean_byok:
        raise HTTPException(
            400,
            "BYOK mode with AI synthesis requires an X-LLM-Api-Key header.",
        )

    try:
        if hasattr(session, "execute"):
            await consume_global_resource(
                session,
                kind="doc_export",
                amount=1,
                cap=settings.global_daily_exports,
                cost_micros=usd_to_micros(settings.cost_per_export_usd),
            )
        has_secret = bool(clean_byok)
        use_queue_worker = (not has_secret) and body.mode == "managed" and _has_background_worker()
        job_payload = {
            "include_ai_synthesis": body.include_ai_synthesis,
            "include_research": body.include_research,
            "include_conversations": body.include_conversations,
            "mode": body.mode,
            "model": body.model,
            "base_url": body.base_url,
        }
        initial_stage = "queued" if use_queue_worker else "collecting_state"
        job_id = await enqueue_job(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
            job_type="vault_export",
            payload=job_payload,
            initial_status="queued" if use_queue_worker else "running",
            locked_by=None if use_queue_worker else "api-detached",
            stage=initial_stage,
        )
        await session.commit()
        if use_queue_worker:
            await trigger_worker()
        elif job_id:
            launch_detached_vault_export_job(
                job_id=job_id,
                project_uuid=str(project_uuid),
                user_uuid=str(user["user_uuid"]),
                include_ai_synthesis=body.include_ai_synthesis,
                include_research=body.include_research,
                include_conversations=body.include_conversations,
                mode=body.mode,
                byok_api_key=clean_byok,
                base_url=body.base_url,
                model=body.model,
            )
        pct, label = stage_progress("vault_export", initial_stage, "queued" if use_queue_worker else "running")
        return JSONResponse(
            status_code=202,
            content={
                "job_id": job_id,
                "status": "queued" if use_queue_worker else "running",
                "stage": initial_stage,
                "stage_label": label,
                "progress": pct,
                "include_ai_synthesis": body.include_ai_synthesis,
            },
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.get("/projects/{project_uuid}/exports/vault/{job_id}")
async def get_project_vault_export_status(
    project_uuid: uuid.UUID,
    job_id: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    """Poll staged progress and completion metadata for a Project State Vault export job."""
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    row = (
        await session.execute(
            text(
                """
                SELECT job_id, project_uuid, type, status, stage, error, payload,
                       created_at, started_at, finished_at
                FROM jobs
                WHERE job_id = :jid AND project_uuid = :p AND type = 'vault_export'
                """
            ),
            {"jid": str(job_id), "p": str(project_uuid)},
        )
    ).mappings().first()
    if row is None:
        raise HTTPException(404, "Vault export job not found")
    return _serialize_vault_job(dict(row), "vault_export")


@app.get("/projects/{project_uuid}/exports/vault/{job_id}/download")
async def download_project_vault_export(
    project_uuid: uuid.UUID,
    job_id: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    """Stream the completed Project State Vault `.zip` archive."""
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    row = (
        await session.execute(
            text(
                """
                SELECT job_id, project_uuid, status, payload
                FROM jobs
                WHERE job_id = :jid AND project_uuid = :p AND type = 'vault_export'
                """
            ),
            {"jid": str(job_id), "p": str(project_uuid)},
        )
    ).mappings().first()
    if row is None:
        raise HTTPException(404, "Vault export job not found")
    if row.get("status") != "succeeded":
        raise HTTPException(409, "Vault export is not ready for download yet")

    raw_payload = row.get("payload")
    if isinstance(raw_payload, str):
        try:
            raw_payload = json.loads(raw_payload)
        except ValueError:
            raw_payload = {}
    result_obj = (raw_payload or {}).get("result") if isinstance(raw_payload, dict) else None
    if not isinstance(result_obj, dict):
        raise HTTPException(404, "Vault export file metadata missing")

    storage_path = str(result_obj.get("storage_path") or "")
    expected_prefix = f"exports/{project_uuid}/{job_id}/"
    if not storage_path.startswith(expected_prefix):
        raise HTTPException(404, "Vault export file not found")
    filename = str(result_obj.get("filename") or "project-vault.zip").replace('"', "")
    try:
        zip_bytes = await download_file(storage_path)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Vault export file is no longer available") from exc
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@app.post("/projects/{project_uuid}/imports/vault", status_code=202)
async def start_project_vault_import(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    file: Annotated[UploadFile, File(...)],
    mode: Annotated[Literal["managed", "byok"], Form()] = "managed",
    model: Annotated[str | None, Form()] = None,
    base_url: Annotated[str | None, Form()] = None,
    x_llm_api_key: Annotated[str | None, Header()] = None,
):
    """Upload a CosmoGraph or external Markdown Vault `.zip` and start an async staged import job."""
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True)
    raw_name = (file.filename or "").strip()
    if not raw_name.lower().endswith(".zip"):
        raise HTTPException(400, "Vault import requires a .zip archive")

    data = await file.read(MAX_VAULT_ZIP_BYTES + 1)
    if not data:
        raise HTTPException(400, "Uploaded vault archive is empty")
    if len(data) > MAX_VAULT_ZIP_BYTES:
        raise HTTPException(
            413,
            f"Vault archive exceeds maximum size ({MAX_VAULT_ZIP_BYTES // (1024 * 1024)} MB)",
        )
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise HTTPException(400, "Uploaded file is not a valid ZIP archive")
    try:
        validate_and_read_vault_zip(data)
    except VaultArchiveError as exc:
        raise HTTPException(400, str(exc)) from exc

    clean_byok = (x_llm_api_key or "").strip() or None
    upload_id = str(uuid.uuid4())
    storage_path = f"imports/{project_uuid}/{upload_id}/upload.zip"
    try:
        await upload_bytes(data, "application/zip", storage_path)
        has_secret = bool(clean_byok)
        use_queue_worker = (not has_secret) and mode == "managed" and _has_background_worker()
        job_payload = {
            "storage_path": storage_path,
            "filename": raw_name[:200],
            "mode": mode,
            "model": model,
            "base_url": base_url,
        }
        initial_stage = "queued" if use_queue_worker else "validating_archive"
        job_id = await enqueue_job(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
            job_type="vault_import",
            payload=job_payload,
            initial_status="queued" if use_queue_worker else "running",
            locked_by=None if use_queue_worker else "api-detached",
            stage=initial_stage,
        )
        await session.commit()
        if use_queue_worker:
            await trigger_worker()
        elif job_id:
            launch_detached_vault_import_job(
                job_id=job_id,
                project_uuid=str(project_uuid),
                user_uuid=str(user["user_uuid"]),
                storage_path=storage_path,
                mode=mode,
                byok_api_key=clean_byok,
                base_url=base_url,
                model=model,
            )
        pct, label = stage_progress("vault_import", initial_stage, "queued" if use_queue_worker else "running")
        return JSONResponse(
            status_code=202,
            content={
                "job_id": job_id,
                "status": "queued" if use_queue_worker else "running",
                "stage": initial_stage,
                "stage_label": label,
                "progress": pct,
            },
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.get("/projects/{project_uuid}/imports/vault/{job_id}")
async def get_project_vault_import_status(
    project_uuid: uuid.UUID,
    job_id: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    """Poll staged progress and completion counts for a Project State Vault import job."""
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    row = (
        await session.execute(
            text(
                """
                SELECT job_id, project_uuid, type, status, stage, error, payload,
                       created_at, started_at, finished_at
                FROM jobs
                WHERE job_id = :jid AND project_uuid = :p AND type = 'vault_import'
                """
            ),
            {"jid": str(job_id), "p": str(project_uuid)},
        )
    ).mappings().first()
    if row is None:
        raise HTTPException(404, "Vault import job not found")
    return _serialize_vault_job(dict(row), "vault_import")


# ---------------------------------------------------------------------------
# Interactive Discovery Canvas & Captured Knowledge Inspector
# ---------------------------------------------------------------------------


@app.post("/canvas/bootstrap")
async def bootstrap_discovery_canvas_route(
    body: CanvasBootstrapRequest,
    user: CurrentUser,
    session: DBSession,
):
    try:
        return await bootstrap_canvas_project(
            session,
            user_uuid=str(user["user_uuid"]),
            initial_prompt=body.initial_prompt,
            title=body.title,
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.get("/boards")
async def list_global_boards_dashboard_route(
    user: CurrentUser,
    session: DBSession,
    project_uuid: uuid.UUID | None = None,
    session_uuid: uuid.UUID | None = None,
    diagram_kind: str | None = None,
    search: str | None = None,
    sort: Literal["updated_desc", "created_desc", "title_asc"] = "updated_desc",
    limit: int = 120,
):
    u_str = str(user["user_uuid"])
    p_str = str(project_uuid) if project_uuid else None
    if project_uuid is not None:
        await _ensure_member(session, project_uuid=project_uuid, user_uuid=u_str)
    use_cache = isinstance(session, AsyncSession)
    cache_key = f"boards:{u_str}:{p_str or ''}:{session_uuid or ''}:{diagram_kind or ''}:{(search or '').strip().lower()}:{sort}:{limit}"
    if use_cache:
        hit, cached = read_response_cache.get(cache_key)
        if hit:
            return cached
    try:
        res = await list_boards_dashboard(
            session,
            user_uuid=u_str,
            project_uuid=p_str,
            session_uuid=str(session_uuid) if session_uuid else None,
            diagram_kind=diagram_kind,
            search=search,
            sort=sort,
            limit=limit,
        )
        if use_cache:
            tags = {user_tag(u_str), "global:boards"}
            if p_str:
                tags.add(project_tag(p_str))
            for b in res.get("boards", []):
                if b.get("project_uuid"):
                    tags.add(project_tag(str(b["project_uuid"])))
            read_response_cache.set(cache_key, res, ttl=20.0, tags=tags)
        return res
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.get("/projects/{project_uuid}/boards")
async def list_project_boards_dashboard_route(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    session_uuid: uuid.UUID | None = None,
    diagram_kind: str | None = None,
    search: str | None = None,
    sort: Literal["updated_desc", "created_desc", "title_asc"] = "updated_desc",
    limit: int = 120,
):
    u_str = str(user["user_uuid"])
    p_str = str(project_uuid)
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=u_str)
    use_cache = isinstance(session, AsyncSession)
    cache_key = f"pboards:{u_str}:{p_str}:{session_uuid or ''}:{diagram_kind or ''}:{(search or '').strip().lower()}:{sort}:{limit}"
    if use_cache:
        hit, cached = read_response_cache.get(cache_key)
        if hit:
            return cached
    try:
        res = await list_boards_dashboard(
            session,
            user_uuid=u_str,
            project_uuid=p_str,
            session_uuid=str(session_uuid) if session_uuid else None,
            diagram_kind=diagram_kind,
            search=search,
            sort=sort,
            limit=limit,
        )
        if use_cache:
            read_response_cache.set(
                cache_key,
                res,
                ttl=20.0,
                tags=(project_tag(p_str), user_tag(u_str), "global:boards"),
            )
        return res
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.get("/projects/{project_uuid}/canvas/sessions")
async def list_project_canvas_sessions_route(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    u_str = str(user["user_uuid"])
    p_str = str(project_uuid)
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=u_str)
    use_cache = isinstance(session, AsyncSession)
    cache_key = f"canvas_sessions:{p_str}:{u_str}"
    if use_cache:
        hit, cached = read_response_cache.get(cache_key)
        if hit:
            return cached
    try:
        res = await list_canvas_sessions(
            session,
            project_uuid=p_str,
            user_uuid=u_str,
        )
        if use_cache:
            read_response_cache.set(
                cache_key,
                res,
                ttl=20.0,
                tags=(project_tag(p_str), user_tag(u_str)),
            )
        return res
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/projects/{project_uuid}/canvas/sessions", status_code=201)
async def create_project_canvas_session_route(
    project_uuid: uuid.UUID,
    body: CreateCanvasSessionRequest,
    user: CurrentUser,
    session: DBSession,
    x_llm_api_key: str | None = Header(default=None),
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    initial_summary: str | None = None
    compacted_cnt = 0
    if body.carry_over_from_convo_uuid:
        try:
            src_convo = await get_accessible_conversation(
                session,
                project_uuid=str(project_uuid),
                convo_uuid=str(body.carry_over_from_convo_uuid),
                user_uuid=str(user["user_uuid"]),
            )
            compact_mode: Literal["managed", "byok"] = "byok" if x_llm_api_key else "managed"
            comp_res = await compact_conversation(
                session,
                project_uuid=str(project_uuid),
                convo_uuid=str(body.carry_over_from_convo_uuid),
                user_uuid=str(user["user_uuid"]),
                mode=compact_mode,
                byok_api_key=x_llm_api_key,
                force=True,
                keep_recent=0,
            )
            initial_summary = comp_res.get("summary") or src_convo.get("summary")
            compacted_cnt = int(
                comp_res.get("compacted_message_count")
                or src_convo.get("compacted_message_count")
                or 0
            )
        except Exception as exc:  # noqa: BLE001
            if hasattr(session, "rollback"):
                await session.rollback()
            _raise_domain_http_error(exc)

    try:
        return await create_canvas_session(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
            title=body.title,
            visibility=body.visibility,
            template_id=body.template_id,
            board_title=body.board_title,
            diagram_kind=body.diagram_kind,
            initial_summary=initial_summary,
            compacted_message_count=compacted_cnt,
            commit=True,
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.patch("/projects/{project_uuid}/canvas/sessions/{session_uuid}")
async def rename_project_canvas_session_route(
    project_uuid: uuid.UUID,
    session_uuid: uuid.UUID,
    body: RenameCanvasSessionRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    try:
        return await rename_canvas_session(
            session,
            project_uuid=str(project_uuid),
            session_uuid=str(session_uuid),
            user_uuid=str(user["user_uuid"]),
            title=body.title,
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.get("/canvas/conversations")
async def list_all_canvas_conversations_route(
    user: CurrentUser,
    session: DBSession,
    project_uuid: uuid.UUID | None = None,
    session_uuid: uuid.UUID | None = None,
    search: str | None = None,
    limit: int = 250,
):
    u_str = str(user["user_uuid"])
    p_str = str(project_uuid) if project_uuid else None
    if project_uuid is not None:
        await _ensure_member(session, project_uuid=project_uuid, user_uuid=u_str)
    use_cache = isinstance(session, AsyncSession)
    cache_key = f"canvas_convos:{u_str}:{p_str or ''}:{session_uuid or ''}:{(search or '').strip().lower()}:{limit}"
    if use_cache:
        hit, cached = read_response_cache.get(cache_key)
        if hit:
            return cached
    try:
        res = await list_all_canvas_conversations(
            session,
            user_uuid=u_str,
            project_uuid=p_str,
            session_uuid=str(session_uuid) if session_uuid else None,
            search=search,
            limit=limit,
        )
        if use_cache:
            tags = {user_tag(u_str), "global:canvas_conversations"}
            if p_str:
                tags.add(project_tag(p_str))
            for item in res.get("conversations", []):
                if item.get("project_uuid"):
                    tags.add(project_tag(str(item["project_uuid"])))
            read_response_cache.set(cache_key, res, ttl=15.0, tags=tuple(tags))
        return res
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.get("/projects/{project_uuid}/canvas/threads")
async def list_project_canvas_threads_route(
    project_uuid: uuid.UUID,
    session_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    board_uuid: uuid.UUID | None = None,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    try:
        return await list_canvas_threads(
            session,
            project_uuid=str(project_uuid),
            session_uuid=str(session_uuid),
            user_uuid=str(user["user_uuid"]),
            board_uuid=str(board_uuid) if board_uuid else None,
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/projects/{project_uuid}/canvas/threads", status_code=201)
async def create_project_canvas_thread_route(
    project_uuid: uuid.UUID,
    body: CreateCanvasThreadRequest,
    user: CurrentUser,
    session: DBSession,
    lightweight: bool = False,
    x_llm_api_key: str | None = Header(default=None),
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    initial_summary: str | None = None
    compacted_cnt = 0
    if body.carry_over_from_convo_uuid:
        try:
            src_convo = await get_accessible_conversation(
                session,
                project_uuid=str(project_uuid),
                convo_uuid=str(body.carry_over_from_convo_uuid),
                user_uuid=str(user["user_uuid"]),
            )
            compact_mode: Literal["managed", "byok"] = "byok" if x_llm_api_key else "managed"
            comp_res = await compact_conversation(
                session,
                project_uuid=str(project_uuid),
                convo_uuid=str(body.carry_over_from_convo_uuid),
                user_uuid=str(user["user_uuid"]),
                mode=compact_mode,
                byok_api_key=x_llm_api_key,
                force=True,
                keep_recent=0,
            )
            initial_summary = comp_res.get("summary") or src_convo.get("summary")
            compacted_cnt = int(
                comp_res.get("compacted_message_count")
                or src_convo.get("compacted_message_count")
                or 0
            )
        except Exception as exc:  # noqa: BLE001
            if hasattr(session, "rollback"):
                await session.rollback()
            _raise_domain_http_error(exc)

    try:
        return await create_canvas_thread(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
            session_uuid=body.session_uuid,
            board_uuid=body.board_uuid,
            title=body.title,
            visibility=body.visibility,
            initial_summary=initial_summary,
            compacted_message_count=compacted_cnt,
            commit=True,
            lightweight=lightweight,
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.delete("/projects/{project_uuid}/canvas/threads/{convo_uuid}")
async def delete_project_canvas_thread_route(
    project_uuid: uuid.UUID,
    convo_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    try:
        return await delete_canvas_thread(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid),
            user_uuid=str(user["user_uuid"]),
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.get("/projects/{project_uuid}/canvas")
async def get_project_canvas_route(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    session_uuid: uuid.UUID | None = None,
    convo_uuid: uuid.UUID | None = None,
    lazy: bool = False,
):
    u_str = str(user["user_uuid"])
    p_str = str(project_uuid)
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=u_str)
    use_cache = isinstance(session, AsyncSession)
    cache_key = f"canvas:{p_str}:{u_str}:{session_uuid or ''}:{convo_uuid or ''}:{int(lazy)}"
    if use_cache:
        hit, cached = read_response_cache.get(cache_key)
        if hit:
            return cached
    try:
        res = strip_internal_canvas_state(
            await get_or_create_canvas_session(
                session,
                project_uuid=p_str,
                user_uuid=u_str,
                session_uuid=str(session_uuid) if session_uuid else None,
                convo_uuid=str(convo_uuid) if convo_uuid else None,
                include_all_scenes=(not lazy),
            )
        )
        if use_cache and not res.get("active_turn_id"):
            read_response_cache.set(
                cache_key,
                res,
                ttl=15.0,
                tags=(project_tag(p_str), user_tag(u_str)),
            )
        return res
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.get("/projects/{project_uuid}/canvas/boards/{board_uuid}")
async def get_canvas_board_detail_route(
    project_uuid: uuid.UUID,
    board_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    try:
        return await get_canvas_board_detail(
            session,
            project_uuid=str(project_uuid),
            board_uuid=str(board_uuid),
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/projects/{project_uuid}/canvas/boards", status_code=201)
async def create_canvas_board_route(
    project_uuid: uuid.UUID,
    body: CreateBoardRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    try:
        return await create_canvas_board(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
            phase=body.phase,
            title=body.title,
            diagram_kind=body.diagram_kind,
            session_uuid=body.session_uuid,
            convo_uuid=body.convo_uuid,
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/projects/{project_uuid}/canvas/boards/batch", status_code=201)
async def create_canvas_boards_batch_route(
    project_uuid: uuid.UUID,
    body: BatchCreateBoardsRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    specs = (
        [b.model_dump() for b in body.boards]
        if body.boards
        else resolve_starter_template(body.template_id)
    )
    try:
        return await create_canvas_boards_batch(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
            boards_spec=specs,
            session_uuid=body.session_uuid,
            convo_uuid=body.convo_uuid,
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/projects/{project_uuid}/canvas/boards/{board_uuid}/duplicate", status_code=201)
async def duplicate_canvas_board_route(
    project_uuid: uuid.UUID,
    board_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    body: DuplicateBoardRequest | None = None,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    try:
        return await duplicate_canvas_board(
            session,
            project_uuid=str(project_uuid),
            board_uuid=str(board_uuid),
            user_uuid=str(user["user_uuid"]),
            new_title=body.title if body else None,
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.put("/projects/{project_uuid}/canvas/boards/{board_uuid}")
async def save_canvas_board_route(
    project_uuid: uuid.UUID,
    board_uuid: uuid.UUID,
    body: SaveBoardRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    try:
        return await save_board_scene(
            session,
            project_uuid=str(project_uuid),
            board_uuid=str(board_uuid),
            body=body,
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/projects/{project_uuid}/canvas/boards/{board_uuid}/visual-review")
async def visual_review_canvas_board_route(
    project_uuid: uuid.UUID,
    board_uuid: uuid.UUID,
    body: CanvasVisualReviewRequest,
    user: CurrentUser,
    session: DBSession,
    x_llm_api_key: Annotated[str | None, Header(alias="X-LLM-Api-Key")] = None,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    try:
        return await review_and_repair_canvas_board(
            session=session,
            project_uuid=str(project_uuid),
            board_uuid=str(board_uuid),
            user_uuid=str(user["user_uuid"]),
            snapshot_data_url=body.snapshot_data_url,
            last_user_prompt=body.last_user_prompt,
            mode=body.mode,
            model=body.model,
            byok_api_key=x_llm_api_key,
            base_url=body.base_url,
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.delete("/projects/{project_uuid}/canvas/boards/{board_uuid}")
async def delete_canvas_board_route(
    project_uuid: uuid.UUID,
    board_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    try:
        return await delete_canvas_board(
            session,
            project_uuid=str(project_uuid),
            board_uuid=str(board_uuid),
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/projects/{project_uuid}/canvas/actions")
async def perform_canvas_action_route(
    project_uuid: uuid.UUID,
    body: CanvasActionRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    try:
        return strip_internal_canvas_state(
            await apply_canvas_action(
                session,
                project_uuid=str(project_uuid),
                user_uuid=str(user["user_uuid"]),
                req=body,
            )
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


class CanvasRewindRequest(BaseModel):
    message_uuid: uuid.UUID
    session_uuid: uuid.UUID | None = None
    convo_uuid: uuid.UUID | None = None
    include_target: bool = True


@app.post("/projects/{project_uuid}/canvas/rewind")
async def rewind_canvas_route(
    project_uuid: uuid.UUID,
    body: CanvasRewindRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    try:
        return await rewind_canvas_turn(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
            message_uuid=str(body.message_uuid),
            session_uuid=str(body.session_uuid) if body.session_uuid else None,
            convo_uuid=str(body.convo_uuid) if body.convo_uuid else None,
            include_target=body.include_target,
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/projects/{project_uuid}/canvas/compact")
async def compact_canvas_conversation_route(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    body: CompactConversationRequest | None = None,
    session_uuid: uuid.UUID | None = None,
    convo_uuid: uuid.UUID | None = None,
    x_llm_api_key: str | None = Header(default=None),
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    req = body or CompactConversationRequest()
    try:
        sess = await get_or_create_canvas_session(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
            session_uuid=str(session_uuid) if session_uuid else None,
            convo_uuid=str(convo_uuid) if convo_uuid else None,
            include_all_scenes=False,
        )
        res = await compact_conversation(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(sess["convo_uuid"]),
            user_uuid=str(user["user_uuid"]),
            model=req.model,
            mode=req.mode,
            byok_api_key=x_llm_api_key,
            base_url=req.base_url,
            force=req.force,
        )
        await session.commit()
        return res
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        _raise_domain_http_error(exc)


@app.post("/projects/{project_uuid}/canvas/turns/stream")
async def stream_canvas_turn_route(
    project_uuid: uuid.UUID,
    body: CanvasTurnRequest,
    user: CurrentUser,
    session: DBSession,
    x_llm_api_key: str | None = Header(default=None),
    x_serp_api_key: SerpApiKeyHeader = None,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    if not query_rate_limiter.allow(str(user["user_uuid"])):
        raise HTTPException(429, "Rate limit exceeded for canvas discovery turns")

    use_detached_db = get_session not in app.dependency_overrides and hasattr(session, "execute")
    if use_detached_db and hasattr(session, "close"):
        await session.close()

    turn_id = str(uuid.uuid4())
    handle = canvas_turn_manager.register(
        turn_id=turn_id,
        project_uuid=str(project_uuid),
        user_uuid=str(user["user_uuid"]),
        session_uuid=body.session_uuid,
    )

    async def _on_event(kind: str, payload: dict[str, Any]) -> None:
        canvas_turn_manager.publish_event(turn_id, kind, payload)

    async def _runner() -> None:
        async def _execute_with_session(active_session: AsyncSession) -> None:
            try:
                await run_canvas_turn(
                    session=active_session,
                    project_uuid=str(project_uuid),
                    user_uuid=str(user["user_uuid"]),
                    query=body.query,
                    turn_id=turn_id,
                    session_uuid=body.session_uuid,
                    convo_uuid=body.convo_uuid,
                    board_uuid=body.board_uuid,
                    phase=body.phase,
                    digest=body.digest,
                    quoted_elements=[q.model_dump() for q in body.quoted_elements],
                    answered_question_ids=list(body.answered_question_ids or []),
                    freehand_snapshot_data_url=body.freehand_snapshot_data_url,
                    ephemeral_attachments=[a.model_dump() for a in body.ephemeral_attachments],
                    mode=body.mode,
                    model=body.model,
                    effort=body.effort,
                    web_search=body.web_search,
                    byok_api_key=x_llm_api_key,
                    serp_api_key=x_serp_api_key,
                    base_url=body.base_url,
                    search_limits_override=body.search_limits,
                    on_event=_on_event,
                )
            except asyncio.CancelledError:
                canvas_turn_manager.finish_cancelled(turn_id)
                raise
            except Exception as exc:
                http_exc = _http_error_for_domain_exc(exc)
                if http_exc is not None:
                    canvas_turn_manager.finish_error(
                        turn_id,
                        {
                            "status": http_exc.status_code,
                            "detail": http_exc.detail,
                        },
                    )
                else:
                    logging.getLogger(__name__).exception("Unhandled error in canvas turn stream")
                    canvas_turn_manager.finish_error(
                        turn_id,
                        {
                            "status": 500,
                            "detail": {
                                "code": "INTERNAL_ERROR",
                                "message": "Unexpected error running discovery canvas turn.",
                            },
                        },
                    )

        if use_detached_db:
            async with SessionLocal() as bg_session:
                await _execute_with_session(bg_session)
        else:
            await _execute_with_session(session)

    handle.task = asyncio.create_task(_runner(), name=f"canvas-turn-{turn_id[:8]}")

    async def _event_stream():
        async for kind, payload in canvas_turn_manager.stream_events(handle):
            if kind == "keepalive":
                yield ": keepalive\n\n"
            else:
                yield _format_sse_frame(kind, payload)

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/projects/{project_uuid}/canvas/turns/{turn_id}/stream")
async def resume_canvas_turn_stream_route(
    project_uuid: uuid.UUID,
    turn_id: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]))
    handle = canvas_turn_manager.get(str(turn_id))
    if handle is not None and handle.project_uuid == str(project_uuid):
        if get_session not in app.dependency_overrides and hasattr(session, "close"):
            await session.close()

        async def _live_stream():
            async for kind, payload in canvas_turn_manager.stream_events(handle):
                if kind == "keepalive":
                    yield ": keepalive\n\n"
                else:
                    yield _format_sse_frame(kind, payload)

        return StreamingResponse(
            _live_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
            },
        )

    # DB fallback if turn already finished, is running on another replica, or container restarted.
    # Resolve the turn's actual `convo_uuid` first so non-default canvas threads (Chat 2/3/4...)
    # are loaded accurately instead of defaulting to the first canvas session.
    use_detached_poll = get_session not in app.dependency_overrides and hasattr(session, "execute")
    turn_convo_uuid: str | None = None
    if hasattr(session, "execute"):
        try:
            convo_row = (
                await session.execute(
                    text(
                        """
                        SELECT m.convo_uuid
                        FROM messages m
                        JOIN conversations c ON c.convo_uuid = m.convo_uuid
                        WHERE m.message_uuid = CAST(:m AS uuid)
                          AND c.project_uuid = CAST(:p AS uuid)
                        LIMIT 1
                        """
                    ),
                    {"m": str(turn_id), "p": str(project_uuid)},
                )
            ).mappings().first()
            if convo_row and convo_row.get("convo_uuid"):
                turn_convo_uuid = str(convo_row["convo_uuid"])
        except Exception:  # noqa: BLE001, S110
            pass

    sess_payload = await get_or_create_canvas_session(
        session,
        project_uuid=str(project_uuid),
        user_uuid=str(user["user_uuid"]),
        convo_uuid=turn_convo_uuid,
    )
    if use_detached_poll and hasattr(session, "close"):
        await session.close()

    msg = next(
        (m for m in sess_payload.get("messages", []) if str(m.get("message_uuid")) == str(turn_id)),
        None,
    )
    if msg is None:
        raise HTTPException(404, "Canvas turn not found")

    def _build_done_payload(cur_sess: dict[str, Any], cur_msg: dict[str, Any]) -> dict[str, Any]:
        return {
            "session_uuid": cur_sess["session_uuid"],
            "project_uuid": cur_sess["project_uuid"],
            "project_name": cur_sess["project_name"],
            "ai_message_uuid": str(turn_id),
            "answer": str(cur_msg.get("content") or ""),
            "phase": cur_sess["phase"],
            "active_board_uuid": cur_sess["active_board_uuid"],
            "boards": cur_sess.get("boards") or [],
            "state": cur_sess["state"],
            "cards": [],
            "patches": [],
            "questions": cur_sess["state"].get("pending_questions") or [],
            "graph_sync": {"synced_nodes": [], "synced_edges": [], "total_nodes": cur_sess["graph_node_count"]},
        }

    async def _db_fallback():
        cur_sess = sess_payload
        cur_msg = msg
        # If the row is still streaming in DB (e.g. running on another replica or finishing commit),
        # poll briefly with keepalives instead of emitting an empty premature `done`.
        poll_attempts = 15 if use_detached_poll else 1
        for attempt in range(poll_attempts):
            status = str(cur_msg.get("status") or "")
            if status == "cancelled":
                yield _format_sse_frame(
                    "cancelled",
                    {"turn_id": str(turn_id), "message": cur_msg.get("error") or "Response stopped by user."},
                )
                return
            if status == "failed":
                yield _format_sse_frame(
                    "error",
                    {"status": 500, "detail": {"message": cur_msg.get("error") or "Canvas turn failed."}},
                )
                return
            if status == "answered":
                yield _format_sse_frame("done", _build_done_payload(cur_sess, cur_msg))
                return
            if attempt + 1 >= poll_attempts:
                yield _format_sse_frame(
                    "error",
                    {
                        "status": 503,
                        "detail": {
                            "code": "TURN_INTERRUPTED",
                            "message": "The server restarted while generating this turn. Please retry.",
                        },
                    },
                )
                return
            yield ": keepalive\n\n"
            await asyncio.sleep(2.0)
            async with SessionLocal() as poll_sess:
                cur_sess = await get_or_create_canvas_session(
                    poll_sess, project_uuid=str(project_uuid), user_uuid=str(user["user_uuid"])
                )
            matched = next(
                (m for m in cur_sess.get("messages", []) if str(m.get("message_uuid")) == str(turn_id)),
                None,
            )
            if matched is None:
                yield _format_sse_frame("error", {"status": 404, "detail": "Canvas turn not found"})
                return
            cur_msg = matched

    return StreamingResponse(
        _db_fallback(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/projects/{project_uuid}/canvas/turns/{turn_id}/cancel")
async def cancel_canvas_turn_route(
    project_uuid: uuid.UUID,
    turn_id: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    handle = canvas_turn_manager.cancel(str(turn_id), project_uuid=str(project_uuid))
    await session.execute(
        text(
            """
            UPDATE messages
            SET status = 'cancelled', error = 'Response stopped by user.', updated_at = now()
            WHERE message_uuid = :m AND status IN ('pending', 'streaming')
            """
        ),
        {"m": str(turn_id)},
    )
    if hasattr(session, "commit"):
        await session.commit()
    return {
        "turn_id": str(turn_id),
        "status": handle.status if handle is not None else "cancelled",
    }


@app.post("/projects/{project_uuid}/canvas/sync-graph")
async def sync_canvas_graph_route(
    project_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
    session_uuid: uuid.UUID | None = None,
    convo_uuid: uuid.UUID | None = None,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    try:
        return await sync_canvas_session_to_graph(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user["user_uuid"]),
            session_uuid=str(session_uuid) if session_uuid else None,
            convo_uuid=str(convo_uuid) if convo_uuid else None,
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.patch("/projects/{project_uuid}/graph/nodes/{node_uuid}")
async def update_graph_node_route(
    project_uuid: uuid.UUID,
    node_uuid: uuid.UUID,
    body: UpdateGraphNodeRequest,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    try:
        return await update_project_graph_node(
            session,
            project_uuid=str(project_uuid),
            node_uuid=str(node_uuid),
            user_uuid=str(user["user_uuid"]),
            name=body.name,
            summary=body.summary,
            status=body.status,
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)


@app.delete("/projects/{project_uuid}/graph/nodes/{node_uuid}")
async def delete_graph_node_route(
    project_uuid: uuid.UUID,
    node_uuid: uuid.UUID,
    user: CurrentUser,
    session: DBSession,
):
    await _ensure_member(
        session, project_uuid=project_uuid, user_uuid=str(user["user_uuid"]), require_write=True
    )
    try:
        return await delete_project_graph_node(
            session,
            project_uuid=str(project_uuid),
            node_uuid=str(node_uuid),
            user_uuid=str(user["user_uuid"]),
        )
    except Exception as exc:  # noqa: BLE001
        if hasattr(session, "rollback"):
            await session.rollback()
        _raise_domain_http_error(exc)
