from contextlib import asynccontextmanager
import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.logging_config import configure_logging
from app.db.mongodb import close_mongo_connection, connect_to_mongo, get_database
from app.routers import admin, agents, auth, claims, items, matches, notifications, recovery, similarity, text_matching, vision
from app.services.fcm_service import initialize_fcm, is_fcm_configured


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger = logging.getLogger("findit.api")
    await connect_to_mongo()
    initialize_fcm()
    logger.info("FindIt AI backend startup complete.")
    yield
    await close_mongo_connection()
    logger.info("FindIt AI backend shutdown complete.")


def create_app() -> FastAPI:
    settings = get_settings()
    logger = configure_logging(settings.log_level)

    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description="Asynchronous FastAPI + MongoDB Atlas (Motor) backend for FindIt AI Campus Lost & Found.",
        lifespan=lifespan,
    )

    # Explicit CORS allowlist for React frontend (never wildcard with credentials)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.get_cors_origin_list(),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )

    @app.middleware("http")
    async def request_logging_and_security_headers(request: Request, call_next):
        request_id = (request.headers.get("X-Request-ID") or uuid.uuid4().hex)[:64]
        start = time.perf_counter()
        client_ip = (
            request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or (request.client.host if request.client else "unknown")
        )

        response = await call_next(request)
        duration_ms = round((time.perf_counter() - start) * 1000, 2)

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if settings.environment.lower() == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        logger.info(
            "HTTP request completed",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
                "client_ip": client_ip,
            },
        )
        return response

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "Unhandled server exception on %s %s",
            request.method,
            request.url.path,
            exc_info=exc,
        )
        detail = (
            "Internal server error."
            if settings.environment.lower() == "production"
            else f"Unexpected server error: {str(exc)}"
        )
        return JSONResponse(status_code=500, content={"detail": detail})

    @app.get(f"{settings.api_prefix}/health", tags=["Health"])
    async def health_liveness() -> dict[str, str]:
        """Fast liveness probe for Docker/Render process supervision."""
        return {
            "status": "ok",
            "service": settings.app_name,
            "environment": settings.environment,
        }

    @app.get(f"{settings.api_prefix}/health/ready", tags=["Health"])
    async def health_readiness() -> JSONResponse:
        """Readiness probe verifying MongoDB Atlas connectivity and runtime dependencies."""
        try:
            db = get_database()
            await db.command("ping")
            return JSONResponse(
                status_code=200,
                content={
                    "status": "ready",
                    "service": settings.app_name,
                    "environment": settings.environment,
                    "database": "connected",
                    "storageBackend": settings.storage_backend,
                    "fcmConfigured": is_fcm_configured(),
                },
            )
        except Exception as exc:
            logger.error("Readiness probe failed: %s", exc)
            return JSONResponse(
                status_code=503,
                content={
                    "status": "not_ready",
                    "service": settings.app_name,
                    "database": "disconnected",
                    "storageBackend": settings.storage_backend,
                    "fcmConfigured": is_fcm_configured(),
                },
            )

    app.include_router(auth.router, prefix=settings.api_prefix)
    app.include_router(items.router, prefix=settings.api_prefix)
    app.include_router(matches.router, prefix=settings.api_prefix)
    app.include_router(claims.router, prefix=settings.api_prefix)
    app.include_router(notifications.router, prefix=settings.api_prefix)
    app.include_router(admin.router, prefix=settings.api_prefix)
    app.include_router(recovery.router, prefix=settings.api_prefix)
    app.include_router(vision.router, prefix=settings.api_prefix)
    app.include_router(similarity.router, prefix=settings.api_prefix)
    app.include_router(text_matching.router, prefix=settings.api_prefix)
    app.include_router(agents.router, prefix=settings.api_prefix)

    return app


app = create_app()
