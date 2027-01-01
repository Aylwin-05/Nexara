import asyncio
import logging
import time
from contextlib import asynccontextmanager

import sentry_sdk
from app.api.v1.api import api_router
from app.core.config import (
    settings,
    validate_production_settings,
    validate_turn_configuration,
)
from app.core.logging import setup_logging
from app.core.middleware import (
    MetricsMiddleware,
    RateLimitMiddleware,
    RequestBodySizeLimitMiddleware,
    RequestIdMiddleware,
    SecurityHeadersMiddleware,
    get_metrics,
)
from app.database.session import AsyncSessionLocal, get_db
from app.dependencies.auth import get_current_user
from app.websocket.redis_bus import bus
from app.websocket.ws import router as websocket_router
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

setup_logging()

logger = logging.getLogger("app.main")

# ==========================================================
# Sentry (observability)
# ==========================================================

if settings.SENTRY_DSN:
    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.APP_ENV,
        traces_sample_rate=0.1 if settings.APP_ENV == "production" else 1.0,
        profiles_sample_rate=0.1 if settings.APP_ENV == "production" else 1.0,
        integrations=[
            FastApiIntegration(),
            SqlalchemyIntegration(),
        ],
    )

# How often the background purge task runs (seconds).
PURGE_INTERVAL_SECONDS = 60

# Handle on the shielded inner tick of the purge loop.  ``asyncio.shield``
# keeps a teardown cancel from interrupting an aiosqlite call, but it also
# orphans the inner task; lifespan awaits it on shutdown so the loop never
# closes with an in-flight tick still running.
_purge_tick: asyncio.Task | None = None


async def _sweep_orphaned_attachments() -> int:
    from app.repositories.attachment_repository import AttachmentRepository
    from app.services.attachment_service import AttachmentService

    async with AsyncSessionLocal() as db:
        if db.bind.dialect.name == "postgresql":
            await db.execute(text("SELECT set_config('app.current_user_id', 'system', true)"))
        return await AttachmentService(AttachmentRepository(db)).sweep_orphaned_files()


async def _orphan_sweep_loop():
    while True:
        try:
            await asyncio.sleep(settings.ORPHAN_SWEEP_INTERVAL_SECONDS)
            removed = await _sweep_orphaned_attachments()
            if removed:
                logger.info("Periodic orphan sweep: removed %d orphaned files", removed)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Periodic orphan sweep failed")


async def _disappearing_messages_loop():
    """Periodically hard-delete messages whose expiry has passed.

    Runs as a background task for the entire lifespan of the
    application.  Each tick opens a fresh session, calls
    ``purge_expired()``, and (when the bus is active) broadcasts
    a ``message_purged`` event so connected clients can evict
    the rows from their local caches.
    """

    from app.repositories.message_repository import (
        MessageRepository,
    )
    from app.websocket.connection_manager import manager

    # A lock ensures a slow tick can never overlap with the next
    # one (which could double-purge and emit duplicate broadcasts
    # under heavy load). Recovery code is idempotent so re-running
    # is harmless, but skipping the overlap keeps things tidy.
    purge_lock = asyncio.Lock()

    async def _tick():
        async with AsyncSessionLocal() as db:
            # Maintenance session: runs across ALL users' expiry
            # rows, so it adopts the 'system' scope the RLS
            # policies admit (see the RLS migration).
            if db.bind.dialect.name == "postgresql":
                from sqlalchemy import text

                await db.execute(text("SELECT set_config('app.current_user_id', 'system', true)"))

            repo = MessageRepository(db)
            purged = await repo.purge_expired()

            await db.commit()

        if purged and bus.active:
            by_conversation: dict[str, list[str]] = {}
            for cid, mid in purged:
                by_conversation.setdefault(str(cid), []).append(str(mid))

            from uuid import UUID

            for cid, msg_ids in by_conversation.items():
                await manager.broadcast(
                    UUID(cid),
                    {
                        "event": "message_purged",
                        "conversation_id": cid,
                        "message_ids": msg_ids,
                    },
                )

        if purged:
            logger.info(
                "Disappearing-message purge: removed %d messages",
                len(purged),
            )

    global _purge_tick
    while True:
        try:
            async with purge_lock:
                # Shield the DB work so a cancellation delivered at
                # teardown (purge_task.cancel()) never interrupts an
                # in-flight aiosqlite call. aiosqlite runs DB ops in
                # a separate thread; cancelling mid-call leaves that
                # thread's future unresolved and the TestClient / anyio
                # portal hangs forever joining it. With the shield the
                # CancelledError is deferred until the session exits
                # cleanly, then propagated. The shield also orphans the
                # inner task on cancel, so _purge_tick keeps the handle
                # for lifespan to await before the loop closes.
                _purge_tick = asyncio.ensure_future(_tick())
                await asyncio.shield(_purge_tick)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Disappearing-message purge task failed")

        try:
            await asyncio.sleep(PURGE_INTERVAL_SECONDS)
        except asyncio.CancelledError:
            raise


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _purge_tick

    # Re-run the production guardrails on every boot so a mis-configured
    # deployment fails fast instead of silently serving insecurely.
    try:
        validate_production_settings(settings)
        if not settings.DEBUG:
            validate_turn_configuration(settings)
    except RuntimeError as exc:
        logger.critical("FATAL: Invalid production configuration on boot: %s", exc)
        raise

    # Decide once, at boot, whether Redis is actually usable. Every
    # Redis-backed store (rate limiting, recovery tokens) reads this
    # verdict, so a missing Redis degrades to the in-process store
    # here instead of raising on each request. This is what lets a
    # single `uvicorn` process run standalone with no sidecar.
    from app.core.redis import probe_redis
    from app.websocket.connection_manager import manager

    await probe_redis()

    await bus.start(manager)

    purge_task = asyncio.create_task(_disappearing_messages_loop())
    orphan_task = (
        asyncio.create_task(_orphan_sweep_loop())
        if settings.ORPHAN_SWEEP_INTERVAL_SECONDS > 0
        else None
    )

    # Reclaim files orphaned by uploads that died between the disk
    # write and the DB commit (client abort / crash). The boot sweep
    # runs before requests are served; the periodic task reuses the
    # same min-age guard so it cannot touch an in-flight upload.
    try:
        orphaned = await _sweep_orphaned_attachments()
        if orphaned:
            logger.info(
                "Startup attachment sweep: removed %d orphaned files",
                orphaned,
            )
    except Exception:
        logger.exception("Startup attachment sweep failed")

    try:
        yield
    finally:
        purge_task.cancel()
        try:
            await purge_task
        except asyncio.CancelledError:
            pass

        # purge_task.cancel() orphans the shielded inner tick (that is
        # what the shield is for). Await it here, while the loop is
        # still alive, so _cancel_all_tasks at portal teardown never
        # cancels it mid-aiosqlite call.
        tick, _purge_tick = _purge_tick, None
        if tick is not None and not tick.done():
            try:
                await asyncio.wait_for(asyncio.shield(tick), 5)
            except asyncio.TimeoutError:
                logger.warning("Purge tick did not finish within 5s of shutdown")
            except asyncio.CancelledError:
                pass

        if orphan_task is not None:
            orphan_task.cancel()
            try:
                await orphan_task
            except asyncio.CancelledError:
                pass

        await bus.stop()

        from app.core.redis import close_redis_client

        await close_redis_client()


app = FastAPI(
    title="Nexara API",
    description=(
        "End-to-end encrypted messaging platform built with the "
        "Signal Protocol. Provides user authentication, real-time "
        "messaging via WebSockets, encrypted media attachments, "
        "stories, voice/video call ICE configuration, and "
        "disappearing messages — all backed by PostgreSQL, Redis, "
        "and a React + Vite frontend."
    ),
    version="1.0.0",
    docs_url="/docs" if settings.APP_ENV == "development" else None,
    redoc_url="/redoc" if settings.APP_ENV == "development" else None,
    openapi_url="/openapi.json" if settings.APP_ENV == "development" else None,
    # debug deliberately left off: Starlette's debug=True makes
    # ServerErrorMiddleware render full Python/SQL tracebacks in HTTP
    # responses and bypasses the sanitizing exception handler below.
    # Tracebacks still reach the server log via logger.exception.
    redirect_slashes=False,
    lifespan=lifespan,
    contact={
        "name": "Nexara Team",
        "email": settings.SMTP_FROM_EMAIL,
        "url": "https://github.com/nexara",
    },
    license_info={
        "name": "MIT License",
        "url": "https://opensource.org/licenses/MIT",
    },
    servers=[
        {
            "url": "/",
            "description": "Current deployment",
        },
    ],
)

# ==========================================================
# CORS (env-driven)
# ==========================================================

origins = [origin.strip() for origin in settings.CORS_ORIGINS.split(",") if origin.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ==========================================================
# Host validation + hardening
# ==========================================================

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=[host.strip() for host in settings.ALLOWED_HOSTS.split(",") if host.strip()],
)

app.add_middleware(RateLimitMiddleware)

app.add_middleware(
    SecurityHeadersMiddleware,
    enable_csp=not settings.DEBUG,
)

app.add_middleware(
    RequestIdMiddleware,
    logger=logger,
)

app.add_middleware(MetricsMiddleware)

app.add_middleware(
    RequestBodySizeLimitMiddleware,
    max_bytes=settings.MAX_REQUEST_BODY_SIZE,
)

# ==========================================================
# Global Exception Handlers (always JSON, never plain text)
# ==========================================================


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
):
    errors = [
        {
            "field": ".".join(str(part) for part in error["loc"][1:]),
            "message": error["msg"],
        }
        for error in exc.errors()
    ]

    request_id = getattr(
        request.state,
        "request_id",
        None,
    )

    return JSONResponse(
        status_code=422,
        content={
            "detail": "Invalid request.",
            "errors": errors,
            "request_id": request_id,
        },
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(
    request: Request,
    exc: Exception,
):
    logger.exception(
        "Unhandled exception on %s %s: %s",
        request.method,
        request.url.path,
        exc,
    )

    if settings.SENTRY_DSN:
        sentry_sdk.capture_exception(exc)

    error_response = JSONResponse(
        status_code=500,
        content={
            "detail": "Internal server error.",
            "request_id": getattr(
                request.state,
                "request_id",
                None,
            ),
        },
    )
    return error_response


# ==========================================================
# Health check (load balancer / orchestrator probe)
# ==========================================================


@app.get("/healthz", tags=["ops"])
async def health_check():
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    return JSONResponse(
        status_code=200 if db_ok else 503,
        content={
            "status": "healthy" if db_ok else "degraded",
            "database": "ok" if db_ok else "unreachable",
        },
    )


@app.get(
    "/metrics",
    tags=["ops"],
    dependencies=([] if settings.APP_ENV == "development" else [Depends(get_current_user)]),
)
async def metrics():
    return get_metrics()


# ==========================================================
# REST API Routes
# ==========================================================

app.include_router(
    api_router,
    prefix="/api/v1",
)

# ==========================================================
# WebSocket Routes
# ==========================================================

app.include_router(
    websocket_router,
)

# ==========================================================
# Root Endpoint
# ==========================================================


@app.get("/", tags=["System"])
async def root():
    return {
        "application": settings.APP_NAME,
        "version": "1.0.0",
        "status": "running",
        "docs": "/docs",
        "health": "/health",
        "websocket": "/ws/me",
    }


# ==========================================================
# Health Check
# ==========================================================


@app.get("/health", tags=["System"])
async def health(
    db: AsyncSession = Depends(get_db),
):
    from app.metrics import _start_time

    uptime = round(time.monotonic() - _start_time, 2)

    try:
        await db.execute(text("SELECT 1"))
        database_status = "connected"
        db_ok = True
    except Exception as e:
        logger.error("Health check DB probe failed: %s", e)
        database_status = "unreachable"
        db_ok = False

    redis_status = "connected"
    try:
        from app.core.redis import probe_redis

        redis_ok = await probe_redis()
        redis_status = (
            "connected"
            if redis_ok
            else ("not_configured" if not settings.REDIS_URL else "unreachable")
        )
    except Exception as e:
        logger.warning("Health check Redis probe failed: %s", e)
        redis_status = "unreachable"
        redis_ok = False

    # Only the database is load-bearing: every Redis-backed feature
    # (rate limiting, recovery tokens, WS fan-out) has an in-process
    # fallback, so a missing Redis is a degraded-but-serving state
    # and must not 503 the probe. /healthz remains the strict,
    # database-only check for orchestrators that want a hard signal.
    healthy = db_ok

    return JSONResponse(
        status_code=200 if healthy else 503,
        content={
            "status": "healthy" if redis_ok else "degraded",
            "uptime_seconds": uptime,
            "database": database_status,
            "redis": redis_status,
            "environment": settings.APP_ENV,
        },
    )
