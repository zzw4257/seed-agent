#!/usr/bin/env python3
"""SeedAgent MCP HTTP server (streamable-http) with static Bearer token auth."""

from __future__ import annotations

import os
import sys

from seedagent_mcp.config import load_config


def main() -> None:
    cfg = load_config(require_token=True)
    os.environ["SEED_AGENT_MCP_HTTP"] = "1"

    import seedagent_mcp.server as seedagent_server  # noqa: WPS433

    print(
        "[serve_seedagent_http] Starting SeedAgent MCP server "
        f"on http://{cfg.host}:{cfg.port}{cfg.streamable_http_path} "
        f"(public_url={cfg.public_url})"
    )
    seedagent_server.mcp.run(transport="streamable-http")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[serve_seedagent_http] Fatal: {exc}", file=sys.stderr)
        raise
