from __future__ import annotations

from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings


class StaticTokenVerifier(TokenVerifier):
    """Minimal Bearer token verifier using a static shared secret."""

    def __init__(self, expected_token: str):
        self._expected_token = expected_token

    async def verify_token(self, token: str) -> AccessToken | None:
        if token != self._expected_token:
            return None
        return AccessToken(
            token=token,
            client_id="seedagent-static-token",
            scopes=[],
            expires_at=None,
            resource=None,
        )


def build_auth_settings(public_url: str) -> AuthSettings:
    """Build AuthSettings used by FastMCP middleware."""

    return AuthSettings(
        issuer_url=public_url,
        resource_server_url=public_url,
        required_scopes=[],
    )
