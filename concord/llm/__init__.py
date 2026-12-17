"""LLM provider interface, response cache and structured replies.

`client_from_env()` picks the provider from `CONCORD_LLM_PROVIDER` (`ollama`, the default, or
`none`), the model from `CONCORD_LLM_MODEL` and the Ollama host from `CONCORD_OLLAMA_HOST`.
"""

import os
from pathlib import Path

from concord.llm.client import (
    BudgetExhaustedError,
    CallStats,
    Exchange,
    LLMClient,
    LLMError,
    LLMRequest,
    LLMUnavailableError,
    Message,
    Provider,
    RequestBudget,
    ResponseCache,
    Structured,
    ask_structured,
    parse_reply,
)
from concord.llm.ollama import DEFAULT_HOST, DEFAULT_MODEL, OllamaProvider

DEFAULT_CACHE_DIR = Path(".concord") / "llm-cache"

__all__ = [
    "DEFAULT_CACHE_DIR",
    "BudgetExhaustedError",
    "CallStats",
    "Exchange",
    "LLMClient",
    "LLMError",
    "LLMRequest",
    "LLMUnavailableError",
    "Message",
    "OllamaProvider",
    "Provider",
    "RequestBudget",
    "ResponseCache",
    "Structured",
    "ask_structured",
    "client_from_env",
    "parse_reply",
]


def client_from_env(
    cache_dir: Path | None = DEFAULT_CACHE_DIR, replay_only: bool = False
) -> LLMClient | None:
    """The configured client, or None when `CONCORD_LLM_PROVIDER=none`."""
    provider = os.environ.get("CONCORD_LLM_PROVIDER", "ollama").strip().lower()
    if provider == "none":
        return None
    if provider != "ollama":
        raise ValueError(f"unknown CONCORD_LLM_PROVIDER {provider!r} (use ollama or none)")
    ollama = OllamaProvider(
        model=os.environ.get("CONCORD_LLM_MODEL", DEFAULT_MODEL),
        host=os.environ.get("CONCORD_OLLAMA_HOST", DEFAULT_HOST),
    )
    cache = ResponseCache(cache_dir) if cache_dir is not None else None
    return LLMClient(ollama, cache, replay_only=replay_only)
