"""FastAPI orchestration layer for Farm Memory Agent."""

from __future__ import annotations

import hmac
import logging
import os
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .config import load_settings
from .errors import AppError, SeedDisabled, Unauthorized
from .factory import build_service

logger = logging.getLogger(__name__)


class FarmCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    location: str = Field(min_length=1, max_length=120)
    crop: str = Field(min_length=1, max_length=60)
    soil_type: str = Field(min_length=1, max_length=120)
    plot_size_acres: float | None = Field(default=None, gt=0, le=100000)
    farmer_language: str = Field(default="", max_length=60)


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    farm_id: str = Field(min_length=1, max_length=120)
    prompt: str = Field(min_length=1, max_length=2000)
    history: list[ChatTurn] | None = Field(default=None, max_length=20)


def _error_response(exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict())


def create_app(service: Any = None) -> FastAPI:
    """Application factory. Pass `service` in tests to inject fakes."""
    seed_token = ""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        nonlocal seed_token
        if service is not None:
            app.state.service = service
            seed_token = (os.getenv("ADMIN_SEED_TOKEN") or "").strip()
        else:
            # Fail loudly at startup when keys or the memory URL are wrong.
            settings = load_settings(require_keys=True)
            seed_token = settings.admin_seed_token
            app.state.service = build_service(settings)
        logger.info("Farm Memory Agent API started")
        try:
            yield
        finally:
            memory = getattr(app.state.service, "memory", None)
            if memory is not None and hasattr(memory, "close"):
                memory.close()

    app = FastAPI(
        title="Farm Memory Agent API",
        version="1.0.0",
        description="Crop advisory API with per-farm persistent memory (Hindsight + Groq).",
        lifespan=lifespan,
    )

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return _error_response(exc)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        location = ".".join(str(p) for p in first.get("loc", []) if p != "body")
        message = first.get("msg", "Invalid request.")
        if location:
            message = f"{location}: {message}"
        return JSONResponse(
            status_code=400,
            content={"error": "invalid_request", "message": message, "retryable": False},
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error: %s", exc)
        return JSONResponse(
            status_code=500,
            content={"error": "internal_error", "message": "Unexpected server error.", "retryable": True},
        )

    def svc(request: Request) -> Any:
        return request.app.state.service

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/farms")
    def list_farms(request: Request) -> list[dict]:
        return svc(request).list_farms()

    @app.post("/farms")
    def create_farm(body: FarmCreate, request: Request) -> dict:
        return svc(request).create_farm(
            name=body.name,
            location=body.location,
            crop=body.crop,
            soil_type=body.soil_type,
            plot_size_acres=body.plot_size_acres,
            farmer_language=body.farmer_language,
        )

    @app.get("/farms/{farm_id}")
    def get_farm(farm_id: str, request: Request) -> dict:
        return svc(request).get_farm(farm_id)

    @app.post("/chat")
    def chat(body: ChatRequest, request: Request) -> dict:
        history = [t.model_dump() for t in (body.history or [])]
        return svc(request).chat(body.farm_id, body.prompt, history=history)

    @app.get("/farms/{farm_id}/memories")
    def farm_memories(
        farm_id: str,
        request: Request,
        type: str | None = Query(default=None),  # noqa: A002
        limit: int = Query(default=100, ge=1, le=500),
    ) -> list[dict]:
        return svc(request).memories(farm_id, type=type, limit=limit)

    @app.get("/farms/{farm_id}/know")
    def farm_know(farm_id: str, request: Request) -> dict:
        return svc(request).know(farm_id)

    @app.post("/admin/seed")
    def admin_seed(request: Request, token: str | None = Query(default=None)) -> dict:
        if not seed_token:
            raise SeedDisabled()
        supplied = token or request.headers.get("X-Admin-Token") or ""
        if not hmac.compare_digest(supplied.encode("utf-8"), seed_token.encode("utf-8")):
            raise Unauthorized("Invalid seed token.")
        return svc(request).seed()

    return app


# Uvicorn entry point: `uvicorn app.api:app`.
# Bad configuration fails loudly in the lifespan startup (missing keys, localhost memory URL).
app = create_app()
