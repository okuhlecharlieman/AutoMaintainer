from openai import AsyncOpenAI, APIConnectionError
from typing import List, Dict, Any, Optional
from core.config import get_settings, ModelConfig
from services.openrouter_catalog import catalog as openrouter_catalog
import asyncio
import json
import re
import logging

logger = logging.getLogger(__name__)

RATE_LIMIT_RETRIES = 2
RATE_LIMIT_BASE_DELAY = 5
LLM_CALL_TIMEOUT = 90  # seconds — default max time for a single LLM API call
LLM_CALL_TIMEOUT_DEVELOPER = 120  # seconds — longer timeout for large models (Developer agent)
LLM_CALL_TIMEOUT_FALLBACK = 60  # seconds — shorter timeout for fallback models (should be faster)


class RateLimitExhausted(Exception):
    """All retries exhausted due to rate limiting on a specific model."""

    def __init__(self, model: str, original_error: Exception):
        self.model = model
        self.original_error = original_error
        super().__init__(f"Rate limit exhausted on {model} after retries: {original_error}")


class ModelUnavailable(Exception):
    """A provider cannot serve this model; safe to try a configured alternative."""

    def __init__(self, model: str, status: Optional[int] = None):
        detail = f"HTTP {status}" if status else "connection failure"
        super().__init__(
            f"Model '{model}' is unavailable at its provider ({detail}). "
            "Choose another configured model in Settings, save, and retry."
        )


class LLMClient:
    """Client for a single LLM provider/model combination."""

    def __init__(self, config: ModelConfig):
        self.config = config
        self.client = AsyncOpenAI(
            api_key=config.api_key,
            base_url=config.base_url,
            max_retries=0,  # This layer owns retries and fallback budgets.
        )
        self.model = config.model
        self.last_used_model = config.model

    def _is_openrouter(self) -> bool:
        return "openrouter.ai" in (self.config.base_url or "")

    def is_retired(self) -> bool:
        if not self._is_openrouter():
            return False
        listed = openrouter_catalog.is_listed(self.model)
        return listed is False

    async def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict] = None,
        call_timeout: Optional[int] = None,
    ) -> str:
        timeout = call_timeout or LLM_CALL_TIMEOUT
        kwargs: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature or self.config.temperature,
        }
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        if response_format:
            kwargs["response_format"] = response_format

        last_error: Optional[Exception] = None
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            try:
                response = await asyncio.wait_for(
                    self.client.chat.completions.create(**kwargs),
                    timeout=timeout,
                )
                self.last_used_model = self.model
                return response.choices[0].message.content or ""
            except asyncio.TimeoutError:
                logger.error("LLM call to %s timed out after %ds", self.model, timeout)
                raise TimeoutError(f"LLM call to {self.model} timed out after {timeout}s")
            except Exception as e:
                status = getattr(e, "status_code", None)
                if status in {404, 408, 500, 502, 503, 504} or isinstance(e, APIConnectionError):
                    raise ModelUnavailable(self.model, status) from e
                is_rate_limit = status == 429
                if is_rate_limit:
                    last_error = e
                    if attempt < RATE_LIMIT_RETRIES:
                        delay = RATE_LIMIT_BASE_DELAY * (attempt + 1)
                        if hasattr(e, 'response') and e.response is not None:
                            try:
                                body = e.response.json()
                                hint = body.get("error", {}).get("metadata", {}).get("retry_after_seconds", delay)
                                delay = max(int(hint), RATE_LIMIT_BASE_DELAY)
                            except Exception:
                                pass
                        logger.warning(
                            "Rate limited on %s (attempt %d/%d), retrying in %ds",
                            self.model, attempt + 1, RATE_LIMIT_RETRIES, delay,
                        )
                        await asyncio.sleep(delay)
                        continue
                    # All retries exhausted — raise specific exception for fallback
                    raise RateLimitExhausted(self.model, e) from e
                logger.error(f"LLM API error ({self.model}): {e}")
                raise
        # Should not reach here, but just in case
        raise RateLimitExhausted(self.model, last_error or RuntimeError("Unknown rate limit error"))

    async def structured_chat(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        retries: int = 1,
        call_timeout: Optional[int] = None,
    ) -> Dict[str, Any]:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        output = ""
        for attempt in range(retries + 1):
            output = await self.chat(
                messages=messages,
                temperature=temperature or 0.3,
                max_tokens=max_tokens,
                response_format={"type": "json_object"},
                call_timeout=call_timeout,
            )
            parsed = self._extract_json(output)
            if parsed is not None:
                return parsed

            logger.warning(
                "Attempt %d/%d: Failed to parse JSON from %s — len=%d, raw[:200]: %s",
                attempt + 1, retries + 1, self.model, len(output), output[:200],
            )

            if attempt < retries:
                # Fresh retry with shorter reinforcement (don't append old response to avoid bloat)
                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt + "\n\nIMPORTANT: Respond with ONLY valid JSON. No markdown fences, no extra text. Keep the response concise."},
                ]

        logger.error("All %d attempts to get valid JSON failed for %s", retries + 1, self.model)
        return {"raw_response": output[:2000], "error": "failed_to_parse_json"}

    def _extract_json(self, text: str) -> Optional[Dict[str, Any]]:
        """Try to extract JSON from an LLM response, handling markdown fences, prose wrappers, and truncation."""
        # Try direct parse first
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # Strip markdown code fences (```json ... ``` or ``` ... ```)
        fence_match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL)
        if fence_match:
            try:
                return json.loads(fence_match.group(1).strip())
            except json.JSONDecodeError:
                pass

        # Find first { ... } block that parses as JSON
        brace_match = re.search(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", text, re.DOTALL)
        if brace_match:
            try:
                return json.loads(brace_match.group(0))
            except json.JSONDecodeError:
                pass

        # Broader greedy brace match for deeply nested JSON
        greedy_match = re.search(r"\{.*\}", text, re.DOTALL)
        if greedy_match:
            try:
                return json.loads(greedy_match.group(0))
            except json.JSONDecodeError:
                pass

        # Try to repair truncated JSON by closing open braces/brackets
        repaired = self._repair_truncated_json(text)
        if repaired is not None:
            return repaired

        return None

    def _repair_truncated_json(self, text: str) -> Optional[Dict[str, Any]]:
        """Attempt to repair truncated JSON by closing open structures."""
        # Find the start of JSON
        start = text.find('{')
        if start == -1:
            return None

        candidate = text[start:]
        # Try progressively closing open brackets/braces
        for closing in ['"}]}', '"}]', '"}', '}]}', '}]', '}']:
            try:
                return json.loads(candidate + closing)
            except json.JSONDecodeError:
                continue

        # More aggressive: try to find the last complete "changes" entry
        # and close the array
        try:
            last_brace = candidate.rfind('}')
            if last_brace > 0:
                truncated = candidate[:last_brace + 1]
                for closing in [']}', ']}]}', ']}}']:
                    try:
                        return json.loads(truncated + closing)
                    except json.JSONDecodeError:
                        continue
        except Exception:
            pass

        return None

    async def stream_chat(
        self,
        messages: List[Dict[str, str]],
        temperature: Optional[float] = None,
    ):
        try:
            stream = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=temperature or self.config.temperature,
                stream=True,
            )
            async for chunk in stream:
                if chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        except Exception as e:
            logger.error(f"LLM streaming error ({self.model}): {e}")
            raise


class FallbackLLMClient(LLMClient):
    """Wraps a primary LLMClient with automatic fallback to other models on rate limits."""

    def __init__(self, primary: LLMClient, fallbacks: List[LLMClient]):
        # Reuse the primary transport; resolving settings must not allocate clients.
        self.config = primary.config
        self.client = primary.client
        self.model = primary.model
        self._primary = primary
        self._fallbacks = fallbacks
        self.last_used_model = primary.model

    def _eligible(self, client: LLMClient) -> bool:
        if client.is_retired():
            logger.info("Skipping retired OpenRouter model %s", client.model)
            return False
        if self._primary.model.endswith(":free") and not client.model.endswith(":free"):
            return False
        return True

    async def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict] = None,
        call_timeout: Optional[int] = None,
    ) -> str:
        fallback_timeout = LLM_CALL_TIMEOUT_FALLBACK
        chain: List[LLMClient] = []
        if self._eligible(self._primary):
            chain.append(self._primary)
        else:
            logger.warning("Primary model %s is not in the live OpenRouter catalog, trying fallbacks...", self._primary.model)
        for fb in self._fallbacks:
            if fb.model not in {c.model for c in chain} and self._eligible(fb):
                chain.append(fb)

        last_error: Optional[Exception] = None
        reason = "were unavailable"
        for index, client in enumerate(chain):
            timeout = call_timeout if index == 0 and client is self._primary else fallback_timeout
            try:
                logger.info("Calling model %s (timeout=%ss)", client.model, timeout or LLM_CALL_TIMEOUT)
                result = await client.chat(messages, temperature, max_tokens, response_format, timeout)
                self.last_used_model = client.model
                self.model = client.model
                return result
            except (RateLimitExhausted, TimeoutError, ModelUnavailable) as e:
                last_error = e
                if isinstance(e, TimeoutError):
                    reason = "timed out"
                elif isinstance(e, ModelUnavailable):
                    reason = "is unavailable at its provider"
                else:
                    reason = "exhausted rate limits"
                logger.warning("Model %s %s, trying next...", client.model, reason)
                continue
        raise RuntimeError(
            f"All models failed ({reason}). Primary: {self._primary.model}. "
            f"Tried {len(chain)} eligible model(s). "
            "The backend will keep trying currently listed OpenRouter free models. "
            "Free primary models only fall back to :free models."
        ) from last_error


class LLMRegistry:
    """Manages multiple LLM clients and routes requests to the right model."""

    def __init__(self):
        self._clients: Dict[str, LLMClient] = {}
        self._fallback_order: List[str] = []
        self._runtime_agent_models: Dict[str, str] = {}
        self._load_models()

    def _load_models(self):
        settings = get_settings()
        configs = settings.get_model_configs()

        for alias, config in configs.items():
            self._clients[alias] = LLMClient(config)
            self._fallback_order.append(alias)
            logger.info(f"Registered LLM '{alias}' -> {config.model} @ {config.base_url}")

        if not self._clients:
            logger.warning("No LLM models configured. Check DASHSCOPE_API_KEY or LLM_MODELS.")

    def _openrouter_config(self) -> Optional[ModelConfig]:
        for alias in self._fallback_order:
            client = self._clients.get(alias)
            if client and "openrouter.ai" in (client.config.base_url or ""):
                return client.config
        return None

    def refresh_live_models(self) -> None:
        """Register currently listed OpenRouter free models using the configured OpenRouter key."""
        config = self._openrouter_config()
        if not config:
            return
        openrouter_catalog.refresh()
        existing = {client.model for client in self._clients.values()}
        paid_configured = any(not client.model.endswith(":free") for client in self._clients.values())
        for model_id in openrouter_catalog.ranked_free_ids():
            if model_id in existing:
                continue
            if not model_id.endswith(":free") and not paid_configured:
                continue
            alias = model_id
            self._clients[alias] = LLMClient(ModelConfig(
                api_key=config.api_key,
                base_url=config.base_url,
                model=model_id,
                max_tokens=config.max_tokens,
                temperature=config.temperature,
            ))
            self._fallback_order.append(alias)
            existing.add(model_id)
            logger.info("Registered live OpenRouter model '%s'", model_id)

    def _is_available(self, alias: str) -> bool:
        client = self._clients.get(alias)
        return bool(client) and not client.is_retired()

    def _get_fallbacks(self, exclude_alias: str) -> List[LLMClient]:
        """Get live fallback clients, preferring configured models then ranked free models."""
        self.refresh_live_models()
        exclude_client = self._clients.get(exclude_alias)
        free_only = bool(exclude_client and exclude_client.model.endswith(":free"))
        fallbacks = []
        for alias in self._fallback_order:
            if alias == exclude_alias or alias not in self._clients:
                continue
            client = self._clients[alias]
            if client.is_retired():
                continue
            if free_only and not client.model.endswith(":free"):
                continue
            fallbacks.append(client)
        return fallbacks

    def get_client(self, alias: Optional[str] = None) -> LLMClient:
        """Get a client by alias with automatic fallback on rate limits."""
        settings = get_settings()
        self.refresh_live_models()

        # Resolve the primary alias
        primary_alias = None
        if alias and alias in self._clients:
            primary_alias = alias
        elif settings.default_model in self._clients:
            primary_alias = settings.default_model
            if alias:
                logger.warning(f"Model '{alias}' not found, falling back to '{primary_alias}'")
        elif self._fallback_order:
            primary_alias = self._fallback_order[0]
            logger.warning(f"Model '{alias or settings.default_model}' not found, falling back to '{primary_alias}'")

        if primary_alias and not self._is_available(primary_alias):
            logger.warning("Configured model '%s' is retired; selecting a live fallback", primary_alias)
            primary_alias = None
        if not primary_alias:
            for alias in self._fallback_order:
                if self._is_available(alias):
                    primary_alias = alias
                    break
        if not primary_alias:
            raise RuntimeError("No LLM models configured")

        primary = self._clients[primary_alias]
        fallbacks = self._get_fallbacks(primary_alias)
        return FallbackLLMClient(primary, fallbacks)

    def get_client_for_agent(self, agent_role: str, preferred_model: Optional[str] = None) -> LLMClient:
        """Resolve the best client for a given agent, with fallback on rate limits."""
        settings = get_settings()
        self.refresh_live_models()

        # A saved choice must override a subclass's preferred default.
        primary_alias = self._runtime_agent_models.get(agent_role)
        if primary_alias not in self._clients:
            primary_alias = preferred_model if preferred_model in self._clients else settings.get_agent_model(agent_role)
        if primary_alias not in self._clients:
            primary_alias = None

        if primary_alias and not self._is_available(primary_alias):
            logger.warning("Agent %s model '%s' is retired; selecting a live fallback", agent_role, primary_alias)
            primary_alias = None
        if not primary_alias:
            return self.get_client()

        primary = self._clients[primary_alias]
        fallbacks = self._get_fallbacks(primary_alias)
        return FallbackLLMClient(primary, fallbacks)

    def get_agent_models(self) -> Dict[str, str]:
        """Get effective agent-model assignments (runtime overrides + env defaults)."""
        settings = get_settings()
        roles = ["developer", "reviewer", "architect", "issue_analyst", "qa_tester", "security", "documentation"]
        result = {}
        self.refresh_live_models()
        for role in roles:
            runtime_alias = self._runtime_agent_models.get(role)
            alias = runtime_alias if runtime_alias and runtime_alias in self._clients else settings.get_agent_model(role)
            if not self._is_available(alias):
                alias = next((candidate for candidate in self._fallback_order if self._is_available(candidate)), alias)
            result[role] = alias
        return result

    def resolve_model_for_role(self, agent_role: str) -> str:
        """Return a human-readable 'alias (model_slug)' string for the agent's current model."""
        models = self.get_agent_models()
        alias = models.get(agent_role, "unknown")
        client = self._clients.get(alias)
        if client:
            return f"{alias} ({client.model})"
        return alias

    def set_agent_models(self, overrides: Dict[str, str]) -> Dict[str, str]:
        """Update runtime agent-model assignments. Returns the effective assignments."""
        self.refresh_live_models()
        valid_aliases = {alias for alias in self._clients if self._is_available(alias)}
        for role, alias in overrides.items():
            if alias not in valid_aliases:
                raise ValueError(f"Unknown or retired model alias '{alias}'. Available: {sorted(valid_aliases)}")
            self._runtime_agent_models[role] = alias
        return self.get_agent_models()

    def list_models(self) -> List[Dict[str, str]]:
        """List configured and live models that are currently available."""
        self.refresh_live_models()
        result = []
        settings = get_settings()
        for alias, client in self._clients.items():
            if client.is_retired():
                continue
            result.append({
                "alias": alias,
                "model": client.model,
                "base_url": client.config.base_url,
                "is_default": alias == settings.default_model,
            })
        return result


# Module-level singleton
llm_registry = LLMRegistry()

# Backward-compatible alias
qwen_client = None  # Deprecated: use llm_registry.get_client() instead


def get_llm(model: Optional[str] = None) -> LLMClient:
    """Convenience function to get an LLM client."""
    return llm_registry.get_client(model)
