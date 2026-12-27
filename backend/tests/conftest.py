import pytest


@pytest.fixture(autouse=True)
def isolate_openrouter_catalog():
    """Keep unit tests off the live OpenRouter catalog unless a test opts in."""
    from services.openrouter_catalog import catalog

    catalog._models = {}
    catalog._fetched_at = 0.0
    original_refresh = catalog.refresh

    def _noop_refresh(force: bool = False) -> None:
        return None

    catalog.refresh = _noop_refresh  # type: ignore[method-assign]
    yield
    catalog.refresh = original_refresh  # type: ignore[method-assign]
    catalog._models = {}
    catalog._fetched_at = 0.0
