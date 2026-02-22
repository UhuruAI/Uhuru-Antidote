"""Provider factory and exports.

Usage:
    from antidote.providers import get_provider
    provider = get_provider()          # default from config
    provider = get_provider("ollama")  # specific provider
"""

from __future__ import annotations

from antidote.providers.base import BaseProvider, LLMResponse, Message, ToolDefinition


def get_provider(name: str | None = None) -> BaseProvider:
    """Get a provider by name. Defaults to the config default.

    If providers.chain is set in config, returns a FailoverProvider that
    tries each provider in order before giving up.
    """
    from antidote.config import Config
    config = Config()

    # Check for a failover chain in config
    chain = config.providers.get("chain", None)
    if chain and isinstance(chain, (list,)):
        from antidote.providers.failover import FailoverProvider
        providers = [get_provider(p) for p in chain]
        return FailoverProvider(providers)

    name = name or config.providers.default
    if name == "openrouter":
        from antidote.providers.openrouter import OpenRouterProvider
        return OpenRouterProvider()
    elif name == "ollama":
        from antidote.providers.ollama import OllamaProvider
        return OllamaProvider()
    elif name == "antigravity":
        from antidote.providers.antigravity import AntigravityProvider
        return AntigravityProvider()
    else:
        raise ValueError(f"Unknown provider: {name}")


__all__ = [
    "BaseProvider",
    "LLMResponse",
    "Message",
    "ToolDefinition",
    "get_provider",
]
