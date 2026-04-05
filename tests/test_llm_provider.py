import importlib
import sys
from types import SimpleNamespace


def _load_provider(monkeypatch, **env):
    for key, value in env.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    sys.modules.pop("llm.provider", None)
    import llm.provider as provider

    return importlib.reload(provider)


def _fake_response(text: str):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text), finish_reason="stop")],
        usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        model="openai/gpt-5.4",
    )


def test_get_completion_retries_transient_gateway_error(monkeypatch):
    provider = _load_provider(
        monkeypatch,
        LLM_BASE_URL="https://example.invalid/v1",
        OPENAI_API_BASE="https://example.invalid/v1",
        LLM_API_KEY="k",
        OPENAI_API_KEY="k",
        LLM_MODEL="gpt-5.4",
        LLM_COMPLETION_RETRIES="2",
    )

    calls = {"count": 0}

    def fake_completion(**kwargs):
        calls["count"] += 1
        if calls["count"] < 3:
            raise RuntimeError("502 Bad Gateway")
        return _fake_response("OK")

    monkeypatch.setattr(provider, "completion", fake_completion)
    monkeypatch.setattr(provider.time, "sleep", lambda *_args, **_kwargs: None)

    out = provider.get_completion([{"role": "user", "content": "hi"}])
    assert out == "OK"
    assert calls["count"] == 3


def test_compact_error_message_summarizes_html_gateway_page(monkeypatch):
    provider = _load_provider(monkeypatch)
    html_error = RuntimeError("<!DOCTYPE html><html><title>502 Bad gateway</title></html>")
    compact = provider._compact_error_message(html_error)
    assert compact == "upstream 502 Bad Gateway from configured OpenAI-compatible endpoint"


def test_default_fallback_model_disabled_for_custom_gateway(monkeypatch):
    provider = _load_provider(
        monkeypatch,
        LLM_BASE_URL="https://custom.gateway/v1",
        OPENAI_API_BASE=None,
        LLM_MODEL_FALLBACK=None,
    )
    assert provider._FALLBACK_MODEL is None


def test_gpt5_temperature_is_omitted_when_config_requests_unsupported_value(monkeypatch):
    provider = _load_provider(
        monkeypatch,
        LLM_BASE_URL="https://example.invalid/v1",
        OPENAI_API_BASE="https://example.invalid/v1",
        LLM_API_KEY="k",
        OPENAI_API_KEY="k",
        LLM_MODEL="gpt-5.4",
    )

    captured = {}

    def fake_completion(**kwargs):
        captured.update(kwargs)
        return _fake_response("OK")

    monkeypatch.setattr(provider, "completion", fake_completion)
    out = provider.get_completion([{"role": "user", "content": "hi"}], temperature=0.1)
    assert out == "OK"
    assert "temperature" not in captured
