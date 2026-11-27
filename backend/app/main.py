from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.auth import build_auth_router
from app.api.v1.chat import router as chat_router
from app.api.v1.conversations import router as conversations_router
from app.api.v1.documents import router as documents_router
from app.api.v1.evals import router as evals_router
from app.api.v1.jobs import router as jobs_router
from app.api.v1.tenants import router as tenants_router
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.services.queue import close_arq_pool


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
    yield
    await close_arq_pool()


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()

    app = FastAPI(
        title="VaultRAG API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if settings.APP_ENV == "production" else "/docs",
        redoc_url=None if settings.APP_ENV == "production" else "/redoc",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.FRONTEND_URL],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)

    api_v1 = APIRouter(prefix="/api/v1")
    api_v1.include_router(build_auth_router())
    api_v1.include_router(tenants_router)
    api_v1.include_router(documents_router)
    api_v1.include_router(chat_router)
    api_v1.include_router(conversations_router)
    api_v1.include_router(jobs_router)
    api_v1.include_router(evals_router)
    app.include_router(api_v1)

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "env": settings.APP_ENV}

    return app


app = create_app()
