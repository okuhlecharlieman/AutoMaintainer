"""Cache the live OpenRouter model catalog and rank currently available free models."""
from __future__ import annotations

import logging
import threading
import time
from typing import Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
CACHE_TTL_SECONDS = 20 * 60
PREFERRED_FREE_MODELS = [
    "z-ai/glm-5.3:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "google/gemma-4-31b-it:free",
    "prime-intellect/intellect-4:free",
]


class OpenRouterCatalog:
    def __init__(self, ttl_seconds: int = CACHE_TTL_SECONDS):
        self.ttl_seconds = ttl_seconds
        self._models: Dict[str, dict] = {}
        self._fetched_at = 0.0
        self._lock = threading.Lock()

    def refresh(self, force: bool = False) -> None:
        now = time.monotonic()
        with self._lock:
            fresh = self._models and (now - self._fetched_at) < self.ttl_seconds
            if fresh and not force:
                return
        try:
            response = httpx.get(OPENROUTER_MODELS_URL, timeout=10.0)
            response.raise_for_status()
            payload = response.json()
            rows = payload.get("data") or []
            models = {row["id"]: row for row in rows if isinstance(row, dict) and row.get("id")}
            if not models:
                raise ValueError("OpenRouter model list was empty")
            with self._lock:
                self._models = models
                self._fetched_at = time.monotonic()
            logger.info("Cached %d OpenRouter models", len(models))
        except Exception as exc:
            logger.warning("Could not refresh OpenRouter model list: %s", exc)
            if self._models:
                with self._lock:
                    self._fetched_at = time.monotonic()

    def known(self) -> bool:
        self.refresh()
        return bool(self._models)

    def is_listed(self, model_id: str) -> Optional[bool]:
        """True/False when the catalog is known; None if the catalog is unavailable."""
        self.refresh()
        if not self._models:
            return None
        return model_id in self._models

    def context_length(self, model_id: str) -> int:
        row = self._models.get(model_id) or {}
        return int(row.get("context_length") or (row.get("top_provider") or {}).get("context_length") or 0)

    def ranked_free_ids(self) -> List[str]:
        self.refresh()
        free_ids = [model_id for model_id in self._models if model_id.endswith(":free")]
        preferred = [model_id for model_id in PREFERRED_FREE_MODELS if model_id in free_ids]
        rest = [model_id for model_id in free_ids if model_id not in preferred]
        rest.sort(key=lambda model_id: (-self.context_length(model_id), model_id))
        return preferred + rest


catalog = OpenRouterCatalog()
