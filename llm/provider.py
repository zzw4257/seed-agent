"""Unified LLM provider using LiteLLM.

Supports multiple providers:
- Gemini: gemini/gemini-2.0-flash, gemini/gemini-1.5-pro
- OpenAI: openai/gpt-4-turbo, openai/gpt-4o
- MIMO: mimo-v2-flash (Xiaomi's model)
- Custom: OpenAI-compatible APIs via OPENAI_API_BASE
"""

import os
import time
from html import unescape
from typing import List, Dict, Any, Optional
from dataclasses import dataclass
from types import SimpleNamespace

# Load .env file
from dotenv import load_dotenv
load_dotenv()

# Keep SeedAgent startup independent of external LiteLLM metadata fetches.
# Users can still override this explicitly if they want remote model pricing data.
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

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


def _default_fallback_model() -> Optional[str]:
    explicit = os.getenv("LLM_MODEL_FALLBACK")
    if explicit is not None:
        value = _normalize_model_name(explicit, auto_prefix=_AUTO_PREFIX)
        return value or None
    # For custom OpenAI-compatible gateways we should not guess a fallback
    # model; unsupported defaults create avoidable failures.
    if (os.getenv("OPENAI_API_BASE") or os.getenv("LLM_BASE_URL") or "").strip():
        return None
    return _normalize_model_name("openai/gpt-4o-mini", auto_prefix=_AUTO_PREFIX)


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


def _is_transient_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    hints = (
        "502",
        "503",
        "504",
        "bad gateway",
        "gateway",
        "service unavailable",
        "timed out",
        "timeout",
        "connection reset",
        "temporarily unavailable",
        "cloudflare",
        "rate limit",
        "overloaded",
        "internal server error",
    )
    return any(h in msg for h in hints)


def _requires_stream_mode(exc: Exception) -> bool:
    msg = str(exc).lower()
    hints = (
        "stream must be set to true",
        "stream must be true",
        "stream=true",
        "'stream': true",
        "\"stream\": true",
    )
    return any(h in msg for h in hints)


def _compact_error_message(exc: Exception) -> str:
    raw = str(exc).strip() or repr(exc)
    text = unescape(raw)
    lowered = text.lower()
    if "<!doctype html" in lowered or "<html" in lowered:
        if "error code 502" in lowered or "bad gateway" in lowered:
            return "upstream 502 Bad Gateway from configured OpenAI-compatible endpoint"
        if "error code 503" in lowered or "service unavailable" in lowered:
            return "upstream 503 Service Unavailable from configured OpenAI-compatible endpoint"
        if "error code 504" in lowered:
            return "upstream 504 Gateway Timeout from configured OpenAI-compatible endpoint"
        return "HTML error page returned by configured OpenAI-compatible endpoint"
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return repr(exc)
    compact = lines[0]
    # Keep messages short and readable in warnings/report fields.
    if len(compact) > 320:
        compact = compact[:317] + "..."
    return compact


def _effective_temperature(model_name: str, requested_temperature: Optional[float]) -> Optional[float]:
    normalized = (model_name or "").strip().lower()
    if "/gpt-5" in normalized or normalized.startswith("gpt-5"):
        if requested_temperature is None:
            return None
        return 1.0 if abs(float(requested_temperature) - 1.0) < 1e-9 else None
    return requested_temperature


def _get_field(value: Any, name: str, default: Any = None) -> Any:
    if value is None:
        return default
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def _normalize_stream_content(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
                continue
            text = _get_field(item, "text")
            if text is None:
                text = _get_field(item, "content")
            if isinstance(text, str):
                parts.append(text)
        return "".join(parts)
    return str(content)


def _aggregate_stream_response(stream: Any, *, requested_model: str) -> SimpleNamespace:
    text_parts: list[str] = []
    finish_reason: str | None = None
    model_name = requested_model
    usage = SimpleNamespace(prompt_tokens=0, completion_tokens=0, total_tokens=0)
    saw_chunk = False

    for chunk in stream:
        saw_chunk = True
        chunk_model = _get_field(chunk, "model")
        if isinstance(chunk_model, str) and chunk_model.strip():
            model_name = chunk_model

        chunk_usage = _get_field(chunk, "usage")
        if chunk_usage is not None:
            usage = SimpleNamespace(
                prompt_tokens=int(_get_field(chunk_usage, "prompt_tokens", 0) or 0),
                completion_tokens=int(_get_field(chunk_usage, "completion_tokens", 0) or 0),
                total_tokens=int(_get_field(chunk_usage, "total_tokens", 0) or 0),
            )

        choices = _get_field(chunk, "choices") or []
        if not choices:
            continue

        choice = choices[0]
        chunk_finish = _get_field(choice, "finish_reason")
        if chunk_finish:
            finish_reason = str(chunk_finish)

        delta = _get_field(choice, "delta")
        message = _get_field(choice, "message")
        content = _get_field(delta, "content")
        if content is None:
            content = _get_field(message, "content")
        normalized = _normalize_stream_content(content)
        if normalized:
            text_parts.append(normalized)

    if not saw_chunk:
        raise RuntimeError("streaming completion returned no chunks")

    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content="".join(text_parts)),
                finish_reason=finish_reason or "stop",
            )
        ],
        usage=usage,
        model=model_name,
    )


def _completion_with_stream_fallback(params: Dict[str, Any]):
    if bool(params.get("stream")):
        return _aggregate_stream_response(completion(**params), requested_model=str(params["model"]))
    try:
        return completion(**params)
    except Exception as exc:
        if not _requires_stream_mode(exc):
            raise
    stream_params = dict(params)
    stream_params["stream"] = True
    return _aggregate_stream_response(completion(**stream_params), requested_model=str(params["model"]))


def _call_with_resilience(
    *,
    model_name: str,
    messages: List[Dict[str, str]],
    temperature: Optional[float],
    max_tokens: int,
    timeout: int,
    **kwargs: Any,
):
    retries = max(0, int(os.getenv("LLM_COMPLETION_RETRIES", "2")))
    backoff_seconds = max(0.0, float(os.getenv("LLM_RETRY_BACKOFF_SECONDS", "1.0")))
    last_exc: Exception | None = None
    effective_temperature = _effective_temperature(model_name, temperature)
    for attempt in range(retries + 1):
        try:
            params = dict(
                model=model_name,
                messages=messages,
                max_tokens=max_tokens,
                timeout=timeout,
            )
            if effective_temperature is not None:
                params["temperature"] = effective_temperature
            params.update(kwargs)
            return _completion_with_stream_fallback(params)
        except Exception as exc:
            last_exc = exc
            if attempt >= retries or not _is_transient_error(exc):
                break
            time.sleep(backoff_seconds * (attempt + 1))
    assert last_exc is not None
    raise RuntimeError(_compact_error_message(last_exc)) from last_exc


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
_FALLBACK_MODEL = _default_fallback_model()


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
        response = _call_with_resilience(
            model_name=selected_model,
            messages=messages,
            temperature=temperature,
            max_tokens=_config.max_tokens,
            timeout=_config.timeout,
            **kwargs,
        )
    except Exception as exc:
        if _FALLBACK_MODEL and _FALLBACK_MODEL != selected_model and _should_retry_with_fallback(exc):
            response = _call_with_resilience(
                model_name=_FALLBACK_MODEL,
                messages=messages,
                temperature=temperature,
                max_tokens=_config.max_tokens,
                timeout=_config.timeout,
                **kwargs,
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
        response = _call_with_resilience(
            model_name=selected_model,
            messages=messages,
            temperature=_config.temperature,
            max_tokens=_config.max_tokens,
            timeout=_config.timeout,
            **kwargs,
        )
    except Exception as exc:
        if _FALLBACK_MODEL and _FALLBACK_MODEL != selected_model and _should_retry_with_fallback(exc):
            response = _call_with_resilience(
                model_name=_FALLBACK_MODEL,
                messages=messages,
                temperature=_config.temperature,
                max_tokens=_config.max_tokens,
                timeout=_config.timeout,
                **kwargs,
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
