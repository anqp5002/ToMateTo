"""Điểm vào FastAPI của ToMateTo backend.

Khởi động kiểm cấu hình Identity bắt buộc; `/health` không chạm CSDL.
Router GraphQL nghiệp vụ được tích hợp bởi nhóm API.
"""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from strawberry.fastapi import GraphQLRouter

from tomateto.bootstrap.graphql_runtime import configure_graphql, request_context
from tomateto.presentation.graphql.schema import schema
from tomateto.service_kit.clock import Clock
from tomateto.service_kit.errors import ErrorMapper
from tomateto.service_kit.errors import SharedDomainError as DomainError
from tomateto.service_kit.principal import TEST_KEY
from tomateto.services.content.business.contracts import ContentWritePolicy
from tomateto.services.content.integration.media_storage import LocalMediaStorage
from tomateto.services.content.internal_api import router as content_internal_router
from tomateto.services.content.presentation.rest.media import router as media_router
from tomateto.services.discovery.internal_api import router as discovery_internal_router
from tomateto.services.identity.business.config import IdentityConfig
from tomateto.services.identity.internal_api import router as identity_internal_router
from tomateto.services.social.internal_api import router as social_internal_router


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    application.state.identity_config = IdentityConfig.from_env()
    raw_internal_key = os.environ.get("INTERNAL_PRINCIPAL_KEY", "").strip()
    application.state.internal_principal_key = (
        raw_internal_key.encode("utf-8") if raw_internal_key else TEST_KEY
    )
    configure_graphql(application)
    application.state.content_write_policy = ContentWritePolicy()
    application.state.content_clock = Clock()
    application.state.media_storage = LocalMediaStorage(
        Path(os.environ.get("MEDIA_ROOT", "uploads/media"))
    )
    application.state.upload_guard = None
    try:
        yield
    finally:
        engine = getattr(application.state, "graphql_engine", None)
        if engine is not None:
            engine.dispose()
            del application.state.graphql_engine
        if getattr(application.state, "graphql_session_factory", None) is not None:
            del application.state.graphql_session_factory


def _parse_cors_origins(raw: str) -> list[str]:
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


app = FastAPI(title="ToMateTo API", version="0.1.0", lifespan=lifespan)
origins = _parse_cors_origins(os.environ.get("CORS_ORIGINS", ""))
if origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Request-Id"],
    )

mapper = ErrorMapper()


@app.middleware("http")
async def request_id(request: Request, call_next: Any) -> Any:
    request.state.request_id = str(uuid4())
    response = await call_next(request)
    if (
        request.url.path == "/graphql"
        and response.status_code == 400
        and response.headers.get("content-type", "").startswith("text/plain")
    ):
        response = JSONResponse(
            mapper.to_http_body(DomainError("VALIDATION_FAILED")), status_code=400
        )
    response.headers["X-Request-Id"] = request.state.request_id
    return response


@app.exception_handler(DomainError)
async def domain_error(request: Request, error: DomainError) -> JSONResponse:
    return JSONResponse(mapper.to_http_body(error), status_code=mapper.to_http_status(error))


@app.exception_handler(RequestValidationError)
async def request_validation_error(request: Request, error: RequestValidationError) -> Any:
    if not request.url.path.startswith("/media/"):
        return await request_validation_exception_handler(request, error)
    return JSONResponse(mapper.to_http_body(DomainError("VALIDATION_FAILED")), status_code=400)


@app.exception_handler(HTTPException)
async def http_error(request: Request, error: HTTPException) -> Any:
    if request.url.path == "/graphql" and error.status_code == 400:
        return JSONResponse(mapper.to_http_body(DomainError("VALIDATION_FAILED")), status_code=400)
    if not request.url.path.startswith("/media/"):
        return await http_exception_handler(request, error)
    safe = DomainError("VALIDATION_FAILED" if error.status_code == 400 else "NOT_FOUND")
    return JSONResponse(mapper.to_http_body(safe), status_code=error.status_code)


@app.exception_handler(Exception)
async def unexpected_error(request: Request, error: Exception) -> JSONResponse:
    if not request.url.path.startswith("/media/"):
        return JSONResponse({"detail": "Internal Server Error"}, status_code=500)
    return JSONResponse(
        mapper.to_http_body(error),
        status_code=500,
        headers={"X-Request-Id": request.state.request_id},
    )


app.include_router(media_router)
app.include_router(identity_internal_router)
app.include_router(content_internal_router)
app.include_router(social_internal_router)
app.include_router(discovery_internal_router)
app.include_router(GraphQLRouter(schema, context_getter=request_context), prefix="/graphql")


@app.get("/health")
def health() -> dict[str, str]:
    """Báo backend còn sống. Cố ý không truy vấn CSDL."""
    return {"status": "ok"}
