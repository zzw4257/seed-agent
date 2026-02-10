from __future__ import annotations

import json
import os

from mcp.server.fastmcp import FastMCP

from .auth import StaticTokenVerifier, build_auth_settings
from .config import load_config
from .service import SeedAgentService


def _create_mcp() -> FastMCP:
    if (os.environ.get("SEED_AGENT_MCP_HTTP") or "").strip() == "1":
        from mcp.server.transport_security import TransportSecuritySettings

        cfg = load_config(require_token=True)
        auth = build_auth_settings(cfg.public_url)
        verifier = StaticTokenVerifier(cfg.token or "")
        transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=cfg.dns_rebinding_protection,
            allowed_hosts=cfg.allowed_hosts,
            allowed_origins=cfg.allowed_origins,
        )
        return FastMCP(
            "seed-agent-mcp",
            host=cfg.host,
            port=cfg.port,
            streamable_http_path=cfg.streamable_http_path,
            auth=auth,
            token_verifier=verifier,
            transport_security=transport_security,
        )

    return FastMCP("seed-agent-mcp")


mcp = _create_mcp()
_service: SeedAgentService | None = None


def get_service() -> SeedAgentService:
    global _service
    if _service is None:
        _service = SeedAgentService()
    return _service


def _json(data) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


def register_tools(app: FastMCP) -> None:
    @app.tool()
    def seedagent_policy_check(command: str, policy_profile: str = "read_only") -> str:
        """Check whether a command is allowed by the selected SeedAgent policy profile."""

        result = get_service().policy_check(command=command, policy_profile=policy_profile)
        return _json(result)

    @app.tool()
    def seedagent_compile_playbook(
        request: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        policy_profile: str = "read_only",
    ) -> str:
        """Compile a high-level OPS request into a SeedOps playbook."""

        result = get_service().compile_playbook(
            request=request,
            workspace_name=workspace_name,
            attach_output_dir=attach_output_dir,
            attach_name_regex=attach_name_regex,
            policy_profile=policy_profile,
            follow_job=True,
            download_artifacts=False,
            artifacts_dir="./seedops_artifacts",
        )
        return _json(result)

    @app.tool()
    def seedagent_ops(
        request: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        policy_profile: str = "read_only",
        follow_job: bool = True,
        download_artifacts: bool = False,
        artifacts_dir: str = "./seedops_artifacts",
    ) -> str:
        """Execute an OPS request end-to-end: compile, run, follow job, collect artifacts."""

        result = get_service().run_ops(
            request=request,
            workspace_name=workspace_name,
            attach_output_dir=attach_output_dir,
            attach_name_regex=attach_name_regex,
            policy_profile=policy_profile,
            follow_job=follow_job,
            download_artifacts=download_artifacts,
            artifacts_dir=artifacts_dir,
        )
        return _json(result)

    @app.tool()
    def seedagent_artifacts_download(
        job_id: str,
        out_dir: str = "./seedops_artifacts",
        limit: int = 200,
        chunk_bytes: int = 65536,
    ) -> str:
        """Download all artifacts for a job using chunked reads from SeedOps."""

        result = get_service().download_artifacts(
            job_id=job_id,
            out_dir=out_dir,
            limit=limit,
            chunk_bytes=chunk_bytes,
        )
        return _json(result)


register_tools(mcp)
