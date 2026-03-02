"""Unified LLM provider using LiteLLM.

Supports multiple providers:
- Gemini: gemini/gemini-2.0-flash, gemini/gemini-1.5-pro
- OpenAI: openai/gpt-4-turbo, openai/gpt-4o
- MIMO: mimo-v2-flash (Xiaomi's model)
- Custom: OpenAI-compatible APIs via OPENAI_API_BASE
"""

import os
from typing import List, Dict, Any, Optional
from dataclasses import dataclass

# Load .env file
from dotenv import load_dotenv
load_dotenv()

import litellm
from litellm import completion


def _env_bool(name: str, default: bool) -> bool:
    val = (os.getenv(name) or "").strip().lower()
    if not val:
        return default
    if val in {"1", "true", "yes", "y", "on"}:
        return True
    if val in {"0", "false", "no", "n", "off"}:
        return False
    return default


def _normalize_model_name(raw_model: str, *, auto_prefix: bool) -> str:
    model = (raw_model or "").strip()
    if not model:
        return "openai/gpt-4o-mini"
    if auto_prefix and "/" not in model:
        return f"openai/{model}"
    return model


def _should_retry_with_fallback(exc: Exception) -> bool:
    msg = str(exc).lower()
    hints = (
        "model",
        "not found",
        "does not exist",
        "unknown model",
        "invalid model",
    )
    return any(h in msg for h in hints)


# Compatibility bridge: allow project env naming without forcing users to rename keys.
if not (os.getenv("OPENAI_API_KEY") or "").strip():
    llm_key = (os.getenv("LLM_API_KEY") or "").strip()
    if llm_key:
        os.environ["OPENAI_API_KEY"] = llm_key

if not (os.getenv("OPENAI_API_BASE") or "").strip():
    llm_base = (os.getenv("LLM_BASE_URL") or "").strip()
    if llm_base:
        os.environ["OPENAI_API_BASE"] = llm_base

# Configure LiteLLM
litellm.set_verbose = False

# Set custom API base if configured (for MIMO and other OpenAI-compatible APIs)
api_base = os.getenv("OPENAI_API_BASE")
if api_base:
    os.environ["OPENAI_API_BASE"] = api_base

_AUTO_PREFIX = _env_bool("LLM_MODEL_AUTO_PREFIX", True)
_FALLBACK_MODEL = _normalize_model_name(
    os.getenv("LLM_MODEL_FALLBACK", "openai/gpt-4o-mini"),
    auto_prefix=_AUTO_PREFIX,
)


@dataclass
class LLMConfig:
    """LLM configuration."""
    model: str = "mimo-v2-flash"
    temperature: float = 0.3
    max_tokens: int = 4096
    timeout: int = 60


# Default configuration
_config = LLMConfig(
    model=_normalize_model_name(os.getenv("LLM_MODEL", "openai/gpt-4o-mini"), auto_prefix=_AUTO_PREFIX),
    temperature=float(os.getenv("LLM_TEMPERATURE", "0.1")),
    max_tokens=int(os.getenv("LLM_MAX_TOKENS", "4096")),
)


def configure(
    model: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
) -> None:
    """Update LLM configuration.
    
    Args:
        model: Model name (e.g., "gemini/gemini-2.0-flash", "openai/gpt-4o")
        temperature: Sampling temperature (0-1)
        max_tokens: Maximum output tokens
    """
    global _config
    if model:
        _config.model = model
    if temperature is not None:
        _config.temperature = temperature
    if max_tokens is not None:
        _config.max_tokens = max_tokens


def get_completion(
    messages: List[Dict[str, str]],
    model: Optional[str] = None,
    temperature: Optional[float] = None,
    **kwargs
) -> str:
    """Get completion from LLM.
    
    Args:
        messages: List of message dicts with 'role' and 'content'
        model: Override default model
        temperature: Override default temperature
        **kwargs: Additional LiteLLM parameters
        
    Returns:
        Generated text content
    """
    selected_model = _normalize_model_name(model or _config.model, auto_prefix=_AUTO_PREFIX)
    try:
        response = completion(
            model=selected_model,
            messages=messages,
            temperature=temperature if temperature is not None else _config.temperature,
            max_tokens=_config.max_tokens,
            timeout=_config.timeout,
            **kwargs
        )
    except Exception as exc:
        if _FALLBACK_MODEL and _FALLBACK_MODEL != selected_model and _should_retry_with_fallback(exc):
            response = completion(
                model=_FALLBACK_MODEL,
                messages=messages,
                temperature=temperature if temperature is not None else _config.temperature,
                max_tokens=_config.max_tokens,
                timeout=_config.timeout,
                **kwargs
            )
        else:
            raise
    return response.choices[0].message.content


def get_completion_with_metadata(
    messages: List[Dict[str, str]],
    model: Optional[str] = None,
    **kwargs
) -> Dict[str, Any]:
    """Get completion with full response metadata.
    
    Returns:
        Dict with 'content', 'model', 'usage', 'finish_reason'
    """
    selected_model = _normalize_model_name(model or _config.model, auto_prefix=_AUTO_PREFIX)
    try:
        response = completion(
            model=selected_model,
            messages=messages,
            temperature=_config.temperature,
            max_tokens=_config.max_tokens,
            timeout=_config.timeout,
            **kwargs
        )
    except Exception as exc:
        if _FALLBACK_MODEL and _FALLBACK_MODEL != selected_model and _should_retry_with_fallback(exc):
            response = completion(
                model=_FALLBACK_MODEL,
                messages=messages,
                temperature=_config.temperature,
                max_tokens=_config.max_tokens,
                timeout=_config.timeout,
                **kwargs
            )
        else:
            raise
    
    return {
        "content": response.choices[0].message.content,
        "model": response.model,
        "usage": {
            "prompt_tokens": response.usage.prompt_tokens,
            "completion_tokens": response.usage.completion_tokens,
            "total_tokens": response.usage.total_tokens,
        },
        "finish_reason": response.choices[0].finish_reason,
    }


def list_available_models() -> List[str]:
    """List commonly used model identifiers."""
    return [
        # Gemini
        "gemini/gemini-2.0-flash",
        "gemini/gemini-1.5-pro",
        "gemini/gemini-1.5-flash",
        # OpenAI
        "openai/gpt-5.2",
        "openai/gpt-4o",
        "openai/gpt-4-turbo",
        "openai/gpt-4o-mini",
        # Anthropic
        "anthropic/claude-3-5-sonnet-latest",
        "anthropic/claude-3-opus-latest",
        # DeepSeek
        "deepseek/deepseek-chat",
    ]


# Convenience aliases
chat = get_completion
