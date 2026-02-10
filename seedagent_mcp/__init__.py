"""SeedAgent MCP server package.

Keep this module side-effect free. Do not import `server` here, because
`serve_seedagent_http.py` must set environment flags before `server` creates
the FastMCP instance.
"""

__all__: list[str] = []
