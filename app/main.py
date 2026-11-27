"""FastAPI application for AIPM authentication and message persistence."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes.messages import router as messages_router
from app.core.config import get_settings
from app.repositories.message_repository import MessageStoreError
from app.services.message_service import OwnershipError

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Fail on startup when required Supabase settings are missing."""
    get_settings()
    yield


app = FastAPI(
    title="AIPM API",
    description=(
        "AI Project Management Assistant backend. "
        "Validates Supabase access tokens and stores one continuous chat history per user."
    ),
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(messages_router, prefix="/api")


@app.get("/health", tags=["health"], summary="Health check")
def health() -> dict[str, str]:
    """Report that the API process is running."""
    return {"status": "ok"}


@app.exception_handler(OwnershipError)
async def ownership_error_handler(request: Request, exc: OwnershipError) -> JSONResponse:
    logger.warning("Rejected cross-user message access on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=403, content={"detail": "Unauthorized access"})


@app.exception_handler(MessageStoreError)
async def message_store_error_handler(request: Request, exc: MessageStoreError) -> JSONResponse:
    logger.error("Message store failure on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})
