"""FastAPI application factory.

``create_app(settings, service=None)``: no module-level side effects, so tests
build an app around a fake service, and nothing spawns the MCP subprocess or
reads the environment at import time (v0.1 did both).
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib import resources
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, ConfigDict, Field

from kubeinspector import __version__, telemetry
from kubeinspector.api.security import (
    BodySizeLimitMiddleware,
    RateLimiter,
    SecurityHeadersMiddleware,
    check_bearer,
    client_key,
)
from kubeinspector.config import Settings, get_settings
from kubeinspector.service import DailyBudgetExhaustedError, InvestigationService, ServiceBusyError

logger = logging.getLogger(__name__)

STATIC_DIR = Path(str(resources.files("kubeinspector").joinpath("static")))
_DNS1123_LABEL = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")

DEMO_PRESET_PROMPTS = [
    "Why is the checkout pod in the eval-image-pull namespace not starting?",
    "Pods in eval-oom keep restarting. What's wrong?",
    "The web Service in eval-selector has no endpoints. Why?",
    "Why is the api deployment in eval-config not becoming ready?",
]


class InvestigateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1, max_length=20_000)
    namespace: str | None = Field(default=None, max_length=63)


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, default=str)}\n\n"


def create_app(
    settings: Settings | None = None, service: InvestigationService | None = None
) -> FastAPI:
    settings = settings or get_settings()
    limiter = RateLimiter(settings.rate_limit_per_minute)
    token = settings.api_auth_token.get_secret_value() if settings.api_auth_token else None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if service is None:
            app.state.service = InvestigationService(settings)
        else:
            app.state.service = service
        if settings.write_enabled:
            logger.warning(
                "KubeInspector is running with TOOL_POLICY=read-write. Write tools require "
                "human confirmation and are never executed automatically."
            )
        yield
        await app.state.service.close()

    app = FastAPI(
        title="KubeInspector",
        version=__version__,
        description="Secure, read-only-by-default Kubernetes diagnosis agent",
        lifespan=lifespan,
        # No interactive docs on a public demo; fewer surfaces to explain.
        docs_url=None if settings.demo_mode else "/docs",
        redoc_url=None,
        openapi_url=None if settings.demo_mode else "/openapi.json",
    )

    # Middleware order: outermost first in the request path.
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    if settings.cors_allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_allowed_origins,
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "Content-Type"],
            allow_credentials=False,
            max_age=600,
        )
    app.add_middleware(SecurityHeadersMiddleware)

    def require_auth(request: Request) -> None:
        check_bearer(request, token)

    def get_service(request: Request) -> InvestigationService:
        return request.app.state.service

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error", exc_info=exc)
        return JSONResponse({"detail": "internal error"}, status_code=500)

    # ------------------------------------------------------------ public ---
    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    async def readyz(request: Request) -> JSONResponse:
        ready = getattr(request.app.state, "service", None) is not None
        return JSONResponse({"ready": ready}, status_code=200 if ready else 503)

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/api/config")
    async def public_config() -> dict[str, Any]:
        """Non-sensitive settings the UI shows (policy banner, auth prompt, presets)."""
        data = settings.public_summary()
        data["version"] = __version__
        data["preset_prompts"] = DEMO_PRESET_PROMPTS if settings.demo_mode else []
        return data

    # ------------------------------------------------------- authenticated ---
    @app.get("/metrics", include_in_schema=False, dependencies=[Depends(require_auth)])
    async def metrics() -> Response:
        if not settings.metrics_enabled:
            raise HTTPException(status_code=404)
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.post("/api/investigate", dependencies=[Depends(require_auth)])
    async def investigate(
        body: InvestigateRequest,
        request: Request,
        svc: InvestigationService = Depends(get_service),  # noqa: B008
    ) -> StreamingResponse:
        allowed, retry_after = limiter.allow(client_key(request, settings.trust_forwarded_for))
        if not allowed:
            telemetry.RATE_LIMITED.inc()
            telemetry.INVESTIGATIONS.labels(outcome="rejected").inc()
            raise HTTPException(
                status_code=429,
                detail="rate limit exceeded",
                headers={"Retry-After": str(max(1, int(retry_after)))},
            )
        if len(body.prompt) > settings.max_prompt_chars:
            raise HTTPException(
                status_code=422, detail=f"prompt exceeds {settings.max_prompt_chars} characters"
            )
        if body.namespace and not _DNS1123_LABEL.match(body.namespace):
            raise HTTPException(status_code=422, detail="namespace must be a DNS-1123 label")
        try:
            svc.admit()
        except ServiceBusyError as exc:
            telemetry.INVESTIGATIONS.labels(outcome="rejected").inc()
            raise HTTPException(
                status_code=429, detail="server busy, retry shortly", headers={"Retry-After": "5"}
            ) from exc
        except DailyBudgetExhaustedError as exc:
            telemetry.INVESTIGATIONS.labels(outcome="rejected").inc()
            raise HTTPException(
                status_code=429, detail="daily demo budget exhausted; try tomorrow"
            ) from exc

        async def stream() -> AsyncIterator[str]:
            try:
                async for event in svc.investigate(body.prompt, namespace=body.namespace):
                    yield _sse(event)
            except (ServiceBusyError, DailyBudgetExhaustedError):
                yield _sse(
                    {"type": "error", "code": "busy", "message": "server busy, retry shortly"}
                )

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    return app
