import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from models import PipelineStatus
from services.orchestrator import OrchestrationEngine


@pytest.fixture()
def client():
    from core.config import Settings

    test_settings = Settings(
        auth_enabled=True,
        admin_username="admin",
        admin_password="secret123",
        jwt_secret="test-jwt-secret",
        demo_access_enabled=True,
        database_url="sqlite+aiosqlite:///./test_demo_automaintainer.db",
        github_token="",
        dashscope_api_key="",
    )

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def mock_lifespan(app):
        yield

    import main as main_mod
    main_mod.app.router.lifespan_context = mock_lifespan

    with patch("core.config.get_settings", return_value=test_settings), \
         patch("core.auth.get_settings", return_value=test_settings), \
         patch("api.routes.get_settings", return_value=test_settings), \
         patch("main.get_settings", return_value=test_settings):
        main_mod.settings = test_settings
        with TestClient(main_mod.app) as c:
            yield c


def _auth(client, path="/api/auth/demo"):
    if path == "/api/auth/demo":
        token = client.post(path).json()["access_token"]
    else:
        token = client.post("/api/auth/login", json={"username": "admin", "password": "secret123"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_demo_login_issues_demo_user(client):
    resp = client.post("/api/auth/demo")
    assert resp.status_code == 200
    assert resp.json()["user"] == "demo"
    assert resp.json()["access_token"]


def test_demo_user_cannot_start_live_pipeline(client):
    headers = _auth(client)
    resp = client.post("/api/pipelines/start", headers=headers, json={
        "repo_url": "https://github.com/example/app",
        "issue_url": "https://github.com/example/app/issues/1",
        "issue_number": 1,
        "issue_title": "Bug",
    })
    assert resp.status_code == 403


def test_live_pipeline_requires_github_repo_url(client):
    headers = _auth(client, "/api/auth/login")
    resp = client.post("/api/pipelines/start", headers=headers, json={
        "repo_url": "https://evil.example/owner/repo",
        "issue_url": "https://github.com/example/app/issues/1",
        "issue_number": 1,
        "issue_title": "Bug",
    })
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_demo_pipeline_reaches_approval_without_github_or_llm():
    engine = OrchestrationEngine()
    with patch.object(engine, "_persist_pipeline", AsyncMock()), \
         patch("services.demo.asyncio.sleep", AsyncMock()):
        pipeline = await engine.start_pipeline(
            repo_url="https://github.com/automaintainer/demo-login-app",
            issue_url="https://github.com/automaintainer/demo-login-app/issues/42",
            issue_number=42,
            issue_title="Login form crashes on empty password submission",
            owner="demo",
            demo=True,
        )
        task = engine._running.get(pipeline.id)
        if task:
            await asyncio.wait_for(task, timeout=5)
        assert pipeline.status == PipelineStatus.AWAITING_APPROVAL, pipeline.error_message
        assert pipeline.demo is True
        assert pipeline.code_changes
        approved = await engine.approve_pipeline(pipeline.id)
        assert approved.status == PipelineStatus.PR_CREATED
        assert approved.pr_url == "https://github.com/automaintainer/demo-login-app/pull/17"
        assert approved.draft_pr is True


def test_oauth_redirect_includes_state(client):
    with patch("core.github_oauth.get_settings") as mocked:
        mocked.return_value.github_oauth_client_id = "client-id"
        mocked.return_value.github_oauth_redirect_uri = "https://example.test/callback"
        resp = client.get("/api/auth/github", follow_redirects=False)
    assert resp.status_code in (302, 307)
    assert "state=" in resp.headers["location"]
