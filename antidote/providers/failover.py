"""Multi-provider failover for Antidote.

FailoverProvider wraps an ordered list of BaseProvider instances and
automatically falls through to the next provider when the current one
fails with a retryable error (rate limit, server error, timeout).

Configuration (config.json):
    {
      "providers": {
        "chain": ["openrouter", "ollama"]
      }
    }

If "chain" is not set, only the default provider is used (no failover).
"""

from __future__ import annotations

import asyncio
import logging

from antidote.providers.base import BaseProvider, LLMResponse, Message, ToolDefinition

logger = logging.getLogger(__name__)

# Errors that warrant trying the next provider
_RETRYABLE_KEYWORDS = (
    "429",
    "rate limit",
    "rate_limit",
    "500",
    "502",
    "503",
    "504",
    "timeout",
    "connection",
    "unavailable",
    "overloaded",
)


def _is_retryable(exc: Exception) -> bool:
    """Return True if the exception suggests a transient failure."""
    msg = str(exc).lower()
    return any(kw in msg for kw in _RETRYABLE_KEYWORDS)


class FailoverProvider(BaseProvider):
    """Tries providers in order; falls through to the next on failure.

    Usage:
        primary = OpenRouterProvider()
        fallback = OllamaProvider()
        provider = FailoverProvider([primary, fallback])
        response = await provider.chat(messages)
    """

    def __init__(self, providers: list[BaseProvider]) -> None:
        if not providers:
            raise ValueError("FailoverProvider requires at least one provider.")
        self._providers = providers

    async def chat(
        self,
        messages: list[Message],
        tools: list[ToolDefinition] | None = None,
        model: str | None = None,
        temperature: float = 0.7,
    ) -> LLMResponse:
        """Attempt chat() on each provider in order until one succeeds."""
        last_exc: Exception | None = None

        for idx, provider in enumerate(self._providers):
            provider_name = type(provider).__name__
            try:
                if idx > 0:
                    logger.info(
                        "Failover: trying provider %d/%d (%s)",
                        idx + 1,
                        len(self._providers),
                        provider_name,
                    )
                response = await provider.chat(
                    messages=messages,
                    tools=tools,
                    model=model,
                    temperature=temperature,
                )
                if idx > 0:
                    logger.info(
                        "Failover: succeeded with %s after %d attempt(s)",
                        provider_name,
                        idx + 1,
                    )
                return response

            except Exception as exc:
                last_exc = exc
                if _is_retryable(exc) and idx < len(self._providers) - 1:
                    logger.warning(
                        "Failover: %s failed (%s), switching to next provider",
                        provider_name,
                        exc,
                    )
                    # Brief pause before trying next provider
                    await asyncio.sleep(1)
                    continue
                else:
                    # Non-retryable error or last provider — surface it
                    logger.error(
                        "Failover: %s failed with non-retryable error: %s",
                        provider_name,
                        exc,
                    )
                    raise

        # All providers exhausted
        raise RuntimeError(
            f"All {len(self._providers)} provider(s) failed. "
            f"Last error: {last_exc}"
        ) from last_exc
