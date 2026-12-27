from unittest.mock import AsyncMock, patch

import pytest

from core.config import ModelConfig
from services.llm import FallbackLLMClient, LLMClient, LLMRegistry, ModelUnavailable, RateLimitExhausted
from services.openrouter_catalog import OpenRouterCatalog, catalog


def openrouter_client(model: str) -> LLMClient:
    with patch("services.llm.AsyncOpenAI"):
        return LLMClient(ModelConfig(
            api_key="test-key",
            model=model,
            base_url="https://openrouter.ai/api/v1",
        ))


def seed_catalog(models):
    catalog._models = {
        model_id: {"id": model_id, "context_length": ctx}
        for model_id, ctx in models
    }
    catalog._fetched_at = 10**9


def test_catalog_ranks_preferred_free_models_then_context_length():
    local = OpenRouterCatalog()
    local._models = {
        "tiny/other:free": {"id": "tiny/other:free", "context_length": 8000},
        "google/gemma-4-31b-it:free": {"id": "google/gemma-4-31b-it:free", "context_length": 262144},
        "z-ai/glm-5.3:free": {"id": "z-ai/glm-5.3:free", "context_length": 1048576},
        "paid/model": {"id": "paid/model", "context_length": 9999999},
        "nvidia/nemotron-3-ultra-550b-a55b:free": {"id": "nvidia/nemotron-3-ultra-550b-a55b:free", "context_length": 1000000},
        "prime-intellect/intellect-4:free": {"id": "prime-intellect/intellect-4:free", "context_length": 1048576},
    }
    local._fetched_at = 10**9
    local.refresh = lambda force=False: None  # type: ignore[method-assign]
    assert local.ranked_free_ids()[:4] == [
        "z-ai/glm-5.3:free",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
        "google/gemma-4-31b-it:free",
        "prime-intellect/intellect-4:free",
    ]
    assert local.ranked_free_ids()[-1] == "tiny/other:free"


def test_catalog_fetch_failure_keeps_previous_cache():
    local = OpenRouterCatalog()
    local._models = {"z-ai/glm-5.3:free": {"id": "z-ai/glm-5.3:free", "context_length": 1}}
    local._fetched_at = 0
    with patch("services.openrouter_catalog.httpx.get", side_effect=RuntimeError("network down")):
        local.refresh(force=True)
        assert local.is_listed("z-ai/glm-5.3:free") is True


@pytest.mark.asyncio
async def test_retired_primary_is_skipped_for_live_configured_fallback():
    seed_catalog([
        ("z-ai/glm-5.3:free", 100),
        ("google/gemma-4-31b-it:free", 50),
    ])
    catalog.refresh = lambda force=False: None  # type: ignore[method-assign]
    primary = openrouter_client("nvidia/nemotron-3-super-120b-a12b:free")
    fallback = openrouter_client("z-ai/glm-5.3:free")
    primary.chat = AsyncMock(return_value="should-not-run")
    fallback.chat = AsyncMock(return_value="ok")
    wrapped = FallbackLLMClient(primary, [fallback])
    assert await wrapped.chat([]) == "ok"
    primary.chat.assert_not_called()
    fallback.chat.assert_awaited_once()
    assert wrapped.last_used_model == "z-ai/glm-5.3:free"


@pytest.mark.asyncio
async def test_missing_configured_models_fall_back_to_live_free_models():
    seed_catalog([
        ("z-ai/glm-5.3:free", 100),
        ("google/gemma-4-31b-it:free", 50),
    ])
    catalog.refresh = lambda force=False: None  # type: ignore[method-assign]
    with patch.object(LLMRegistry, "_load_models"):
        registry = LLMRegistry()
    retired = openrouter_client("nvidia/nemotron-3-super-120b-a12b:free")
    registry._clients = {"nemotron-super": retired}
    registry._fallback_order = ["nemotron-super"]
    registry.refresh_live_models()
    assert "z-ai/glm-5.3:free" in registry._clients
    client = registry.get_client("nemotron-super")
    assert client._primary.model == "z-ai/glm-5.3:free"


@pytest.mark.asyncio
async def test_rate_limit_and_404_try_next_live_model():
    seed_catalog([
        ("nvidia/nemotron-3-super-120b-a12b:free", 10),
        ("z-ai/glm-5.3:free", 100),
        ("google/gemma-4-31b-it:free", 50),
    ])
    catalog.refresh = lambda force=False: None  # type: ignore[method-assign]
    primary = openrouter_client("nvidia/nemotron-3-super-120b-a12b:free")
    second = openrouter_client("z-ai/glm-5.3:free")
    third = openrouter_client("google/gemma-4-31b-it:free")
    primary.chat = AsyncMock(side_effect=RateLimitExhausted(primary.model, RuntimeError("429")))
    second.chat = AsyncMock(side_effect=ModelUnavailable(second.model, 404))
    third.chat = AsyncMock(return_value="ok")
    wrapped = FallbackLLMClient(primary, [second, third])
    assert await wrapped.chat([]) == "ok"
    assert wrapped.last_used_model == "google/gemma-4-31b-it:free"


def test_settings_list_hides_retired_models_and_includes_live_free_models():
    seed_catalog([("z-ai/glm-5.3:free", 100)])
    catalog.refresh = lambda force=False: None  # type: ignore[method-assign]
    with patch.object(LLMRegistry, "_load_models"):
        registry = LLMRegistry()
    registry._clients = {"nemotron-super": openrouter_client("nvidia/nemotron-3-super-120b-a12b:free")}
    registry._fallback_order = ["nemotron-super"]
    aliases = {item["alias"] for item in registry.list_models()}
    assert "nemotron-super" not in aliases
    assert "z-ai/glm-5.3:free" in aliases
