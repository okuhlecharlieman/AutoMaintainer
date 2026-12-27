from unittest.mock import patch

from fastapi.testclient import TestClient

from services.pipeline_errors import classify_pipeline_error


def test_classify_pipeline_error_includes_stage_model_and_fix():
    message = classify_pipeline_error(
        "analyzing",
        "All models failed (is unavailable at its provider). Primary: nvidia/nemotron-3-super-120b-a12b:free.",
        "z-ai/glm-5.3:free",
    )
    assert "Analyze failed" in message
    assert "unavailable" in message
    assert "z-ai/glm-5.3:free" in message
    assert "Fix:" in message


def test_classify_rate_limit_and_repo_access():
    rate = classify_pipeline_error("developing", "Rate limit exhausted on glm", "z-ai/glm-5.3:free")
    assert "rate limited" in rate
    access = classify_pipeline_error("pending", "GitHub account does not have write access to this repository")
    assert "cannot write" in access


def test_api_health_reports_config_presence_without_values():
    from core.config import Settings

    test_settings = Settings(
        auth_enabled=True,
        admin_username="admin",
        admin_password="secret123",
        jwt_secret="test-jwt-secret",
        cors_origins="http://localhost:3000",
        github_oauth_client_id="",
        github_oauth_client_secret="",
        llm_models="",
        dashscope_api_key="",
        database_url="sqlite+aiosqlite:///./test_health.db",
    )

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def mock_lifespan(app):
        yield

    import main as main_mod
    main_mod.app.router.lifespan_context = mock_lifespan

    with patch("core.config.get_settings", return_value=test_settings), \
         patch("main.get_settings", return_value=test_settings):
        with TestClient(main_mod.app) as client:
            resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["config"]["jwt_secret"] == "present"
    assert data["config"]["cors"] == "present"
    assert data["config"]["llm"] == "missing"
    assert data["config"]["github_oauth"] == "missing"
    dumped = str(data)
    assert "secret123" not in dumped
    assert "test-jwt-secret" not in dumped
