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

# Configure LiteLLM
litellm.set_verbose = False

# Set custom API base if configured (for MIMO and other OpenAI-compatible APIs)
api_base = os.getenv("OPENAI_API_BASE")
if api_base:
    os.environ["OPENAI_API_BASE"] = api_base


@dataclass
class LLMConfig:
    """LLM configuration."""
    model: str = "mimo-v2-flash"
    temperature: float = 0.3
    max_tokens: int = 4096
    timeout: int = 60


# Default configuration
_config = LLMConfig(
    model=os.getenv("LLM_MODEL", "gemini/gemini-2.0-flash"),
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
    response = completion(
        model=model or _config.model,
        messages=messages,
        temperature=temperature if temperature is not None else _config.temperature,
        max_tokens=_config.max_tokens,
        timeout=_config.timeout,
        **kwargs
    )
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
    response = completion(
        model=model or _config.model,
        messages=messages,
        temperature=_config.temperature,
        max_tokens=_config.max_tokens,
        **kwargs
    )
    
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
