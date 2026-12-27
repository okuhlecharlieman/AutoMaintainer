from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware

import json

from api.routes import router, LoginRequest
from core.auth import public_endpoint, create_access_token
from core.config import get_settings
from core.database import init_db, async_session
from core.github_oauth import github_oauth_redirect, github_oauth_callback
from models.orm import RuntimeSettingsORM
from services.llm import llm_registry
from services.memory import memory_service
from services.orchestrator import orchestration_engine

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("AutoMaintainer API starting up...")
    await init_db()
    logger.info("Database initialized")

    async with async_session() as session:
        await orchestration_engine.initialize(session)
        logger.info("Loaded persisted pipelines")

    await memory_service.initialize()
    logger.info("Loaded persisted memories")

    try:
        llm_registry.refresh_live_models()
        logger.info("Refreshed live OpenRouter model catalog")
    except Exception as e:
        logger.warning("Failed to refresh live OpenRouter models: %s", e)

    # Load runtime agent-model overrides from database
    try:
        async with async_session() as session:
            row = await session.get(RuntimeSettingsORM, "agent_models")
            if row:
                overrides = json.loads(row.value)
                llm_registry.set_agent_models(overrides)
                logger.info("Loaded persisted agent-model overrides: %s", overrides)
    except Exception as e:
        logger.warning("Failed to load runtime agent-model settings: %s", e)

    # Load runtime agent-timeout overrides from database
    try:
        async with async_session() as session:
            row = await session.get(RuntimeSettingsORM, "agent_timeouts")
            if row:
                timeout_overrides = json.loads(row.value)
                # Convert string keys back to int values
                orchestration_engine.set_timeouts({k: int(v) for k, v in timeout_overrides.items()})
                logger.info("Loaded persisted agent-timeout overrides: %s", timeout_overrides)
    except Exception as e:
        logger.warning("Failed to load runtime agent-timeout settings: %s", e)

    yield

    logger.info("AutoMaintainer API shutting down...")
    await orchestration_engine.shutdown()
    logger.info("All pipelines stopped")


app = FastAPI(
    title="AutoMaintainer API",
    description="Autonomous Open-Source Developer — AI Engineering Agent",
    version="1.0.0",
    lifespan=lifespan,
)

# ── Middleware (order matters: last-added runs first) ──────────────────────

# Request size limit — reject oversized payloads early
@app.middleware("http")
async def limit_request_size(request: Request, call_next):
    if request.method in ("POST", "PUT", "PATCH"):
        content_length = request.headers.get("content-length")
        if content_length:
            max_bytes = settings.max_request_size_mb * 1024 * 1024
            if int(content_length) > max_bytes:
                return Response(
                    content='{"detail":"Request body too large"}',
                    status_code=413,
                    media_type="application/json",
                )
    return await call_next(request)


# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-API-Key"],
)


# ── Public health endpoints (no auth) ──────────────────────────────────────

def _config_presence() -> dict:
    current = get_settings()
    jwt_ready = bool(current.jwt_secret or current.auth_token or current.admin_password)
    cors_ready = bool(current.cors_origins.strip())
    return {
        "llm": "present" if current.get_model_configs() else "missing",
        "github_oauth": "present" if current.github_oauth_client_id and current.github_oauth_client_secret else "missing",
        "jwt_secret": "present" if jwt_ready else "missing",
        "cors": "present" if cors_ready else "missing",
    }


@app.get("/health", dependencies=[Depends(public_endpoint)])
async def root_health_check():
    return {"status": "healthy", "service": "automaintainer-backend"}


@app.get("/api/health", dependencies=[Depends(public_endpoint)])
async def api_health_check():
    """Public health payload for the frontend status banner. Never includes secret values."""
    config = _config_presence()
    missing = [name for name, state in config.items() if state == "missing"]
    return {
        "status": "healthy" if not missing else "degraded",
        "service": "automaintainer-backend",
        "config": config,
        "missing": missing,
    }


@app.head("/health", dependencies=[Depends(public_endpoint)])
async def root_health_check_head():
    return Response(status_code=200)


@app.get("/", dependencies=[Depends(public_endpoint)])
async def root_status():
    return {"status": "healthy", "service": "automaintainer-backend"}


# ── Login endpoint (public — no auth, registered on app to bypass router-level require_api_key) ──

import secrets as _secrets

@app.post("/api/auth/login", dependencies=[Depends(public_endpoint)])
async def login(request: LoginRequest):
    """Authenticate and receive a JWT access token."""
    if not request.username.strip() or not request.password.strip():
        raise HTTPException(status_code=400, detail="Username and password are required")

    if not settings.auth_enabled:
        token = create_access_token("anonymous")
        return {"access_token": token, "token_type": "bearer"}

    if not settings.admin_password:
        raise HTTPException(status_code=401, detail="Login disabled — no admin password configured")

    if not _secrets.compare_digest(request.username, settings.admin_username) or \
       not _secrets.compare_digest(request.password, settings.admin_password):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    token = create_access_token(settings.admin_username)
    return {"access_token": token, "token_type": "bearer"}


@app.post("/api/auth/demo", dependencies=[Depends(public_endpoint)])
async def demo_login():
    """Issue a demo session for recruiters. No GitHub or admin password required."""
    if not get_settings().demo_access_enabled:
        raise HTTPException(status_code=403, detail="Demo access is disabled")
    token = create_access_token("demo")
    return {"access_token": token, "token_type": "bearer", "user": "demo"}


# ── GitHub OAuth endpoints (public — registered on app to bypass router-level auth) ──

@app.get("/api/auth/github", dependencies=[Depends(public_endpoint)])
async def github_login(request: Request):
    """Redirect to GitHub OAuth authorize page."""
    return await github_oauth_redirect(request)


@app.get("/api/auth/github/callback", dependencies=[Depends(public_endpoint)])
async def github_callback(request: Request):
    """Handle GitHub OAuth callback — exchange code, create user, issue JWT."""
    return await github_oauth_callback(request)


# ── API router ─────────────────────────────────────────────────────────────

app.include_router(router, prefix="/api")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        reload=False,     # NEVER use reload=True in production
        access_log=True,
    )