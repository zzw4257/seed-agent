from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlparse


def _env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "y", "on"}:
        return True
    if normalized in {"0", "false", "no", "n", "off"}:
        return False
    return default


def _env_csv(name: str) -> list[str]:
    raw = os.environ.get(name) or ""
    if not raw.strip():
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def _ensure_leading_slash(path: str) -> str:
    if not path:
        return "/"
    return path if path.startswith("/") else f"/{path}"


@dataclass(frozen=True)
class SeedAgentMcpConfig:
    token: str | None
    host: str
    port: int
    streamable_http_path: str
    public_url: str
    dns_rebinding_protection: bool
    allowed_hosts: list[str]
    allowed_origins: list[str]


def load_config(*, require_token: bool = False) -> SeedAgentMcpConfig:
    """Load SeedAgent MCP server config from environment variables."""

    host = (os.environ.get("SEED_AGENT_MCP_HOST") or "127.0.0.1").strip()
    port = _env_int("SEED_AGENT_MCP_PORT", 8100)
    streamable_http_path = _ensure_leading_slash(os.environ.get("SEED_AGENT_MCP_PATH") or "/mcp")
    public_url = (os.environ.get("SEED_AGENT_MCP_PUBLIC_URL") or f"http://127.0.0.1:{port}").strip()

    token = os.environ.get("SEED_AGENT_MCP_TOKEN") or None
    if require_token and not token:
        raise ValueError("SEED_AGENT_MCP_TOKEN is required to run SeedAgent MCP HTTP server.")

    dns_rebinding_protection = _env_bool("SEED_AGENT_MCP_DNS_REBINDING_PROTECTION", True)
    extra_allowed_hosts = _env_csv("SEED_AGENT_MCP_ALLOWED_HOSTS")
    extra_allowed_origins = _env_csv("SEED_AGENT_MCP_ALLOWED_ORIGINS")

    allowed_hosts: set[str] = {"127.0.0.1:*", "localhost:*", "[::1]:*"}
    allowed_origins: set[str] = {"http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"}
    try:
        parsed = urlparse(public_url)
        hostname = parsed.hostname
        scheme = parsed.scheme or "http"
        if hostname:
            host_for_header = f"[{hostname}]" if ":" in hostname else hostname
            allowed_hosts.add(f"{host_for_header}:*")
            allowed_origins.add(f"{scheme}://{host_for_header}:*")
    except Exception:
        pass

    allowed_hosts.update(extra_allowed_hosts)
    allowed_origins.update(extra_allowed_origins)

    return SeedAgentMcpConfig(
        token=token,
        host=host,
        port=port,
        streamable_http_path=streamable_http_path,
        public_url=public_url,
        dns_rebinding_protection=dns_rebinding_protection,
        allowed_hosts=sorted(allowed_hosts),
        allowed_origins=sorted(allowed_origins),
    )
