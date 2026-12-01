"""Điểm vào FastAPI của ToMateTo backend.

Khởi động kiểm cấu hình Identity bắt buộc; `/health` không chạm CSDL.
Router GraphQL nghiệp vụ được tích hợp bởi nhóm API.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from strawberry.fastapi import GraphQLRouter

from tomateto.bootstrap.graphql_runtime import configure_graphql, request_context
from tomateto.business.identity.config import IdentityConfig
from tomateto.presentation.graphql.discovery.schema import schema


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    application.state.identity_config = IdentityConfig.from_env()
    configure_graphql(application)
    try:
        yield
    finally:
        engine = getattr(application.state, "graphql_engine", None)
        if engine is not None:
            engine.dispose()
            del application.state.graphql_engine
        if getattr(application.state, "graphql_session_factory", None) is not None:
            del application.state.graphql_session_factory


app = FastAPI(title="ToMateTo API", version="0.1.0", lifespan=lifespan)
app.include_router(GraphQLRouter(schema, context_getter=request_context), prefix="/graphql")


@app.get("/health")
def health() -> dict[str, str]:
    """Báo backend còn sống. Cố ý không truy vấn CSDL."""
    return {"status": "ok"}
