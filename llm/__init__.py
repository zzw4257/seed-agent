"""LLM module - Unified LLM interface via LiteLLM."""

from .provider import (
    get_completion,
    get_completion_with_metadata,
    configure,
    list_available_models,
    chat,
    LLMConfig,
)

__all__ = [
    "get_completion",
    "get_completion_with_metadata",
    "configure",
    "list_available_models",
    "chat",
    "LLMConfig",
]
