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
    def seed_agent_policy_check(command: str, policy_profile: str = "read_only") -> str:
        """Check whether a command is allowed by the selected Seed Agent policy profile."""

        result = get_service().policy_check(
            command=command,
            policy_profile=policy_profile,
            invoked_tool="seed_agent_policy_check",
        )
        return _json(result)

    @app.tool()
    def seed_agent_plan(
        request: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        policy_profile: str = "read_only",
        visibility_mode: str = "runtime_full",
    ) -> str:
        """Compile a high-level OPS request into a SeedOps playbook."""

        result = get_service().compile_playbook(
            request=request,
            workspace_name=workspace_name,
            attach_output_dir=attach_output_dir,
            attach_name_regex=attach_name_regex,
            policy_profile=policy_profile,
            visibility_mode=visibility_mode,
            follow_job=True,
            download_artifacts=False,
            artifacts_dir="./seedops_artifacts",
            invoked_tool="seed_agent_plan",
        )
        return _json(result)

    @app.tool()
    def seed_agent_run(
        request: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        policy_profile: str = "read_only",
        visibility_mode: str = "runtime_full",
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
            visibility_mode=visibility_mode,
            follow_job=follow_job,
            download_artifacts=download_artifacts,
            artifacts_dir=artifacts_dir,
            invoked_tool="seed_agent_run",
        )
        return _json(result)

    @app.tool()
    def seed_agent_artifacts_download(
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
            invoked_tool="seed_agent_artifacts_download",
        )
        return _json(result)

    @app.tool()
    def seed_agent_task_catalog(track: str = "all", baseline: str = "all") -> str:
        """List mission tasks by optional track/baseline filters."""

        result = get_service().task_catalog(
            track=track,
            baseline=baseline,
            invoked_tool="seed_agent_task_catalog",
        )
        return _json(result)

    @app.tool()
    def seed_agent_task_begin(
        task_id: str,
        objective: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        context_json: str = "{}",
        visibility_mode: str = "runtime_full",
    ) -> str:
        """Open a task session and return missing inputs/confirmation requirements."""

        result = get_service().task_begin(
            task_id=task_id,
            objective=objective,
            workspace_name=workspace_name,
            attach_output_dir=attach_output_dir,
            attach_name_regex=attach_name_regex,
            context_json=context_json,
            visibility_mode=visibility_mode,
            invoked_tool="seed_agent_task_begin",
        )
        return _json(result)

    @app.tool()
    def seed_agent_task_reply(session_id: str, answers_json: str) -> str:
        """Reply to task questions with JSON object answers."""

        result = get_service().task_reply(
            session_id=session_id,
            answers_json=answers_json,
            invoked_tool="seed_agent_task_reply",
        )
        return _json(result)

    @app.tool()
    def seed_agent_task_execute(
        session_id: str,
        approval_token: str | None = None,
        follow_job: bool = True,
        download_artifacts: bool = False,
        artifacts_dir: str = "./seedops_artifacts",
    ) -> str:
        """Execute a prepared task session through Seed-Agent orchestration."""

        result = get_service().task_execute(
            session_id=session_id,
            approval_token=approval_token,
            follow_job=follow_job,
            download_artifacts=download_artifacts,
            artifacts_dir=artifacts_dir,
            invoked_tool="seed_agent_task_execute",
        )
        return _json(result)

    @app.tool()
    def seed_agent_task_status(session_id: str) -> str:
        """Get latest status and decision log for a task session."""

        result = get_service().task_status(
            session_id=session_id,
            invoked_tool="seed_agent_task_status",
        )
        return _json(result)

    @app.tool()
    def seedagent_policy_check(command: str, policy_profile: str = "read_only") -> str:
        """Deprecated alias for seed_agent_policy_check."""

        result = get_service().policy_check(
            command=command,
            policy_profile=policy_profile,
            invoked_tool="seedagent_policy_check",
        )
        return _json(result)

    @app.tool()
    def seedagent_compile_playbook(
        request: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        policy_profile: str = "read_only",
        visibility_mode: str = "runtime_full",
    ) -> str:
        """Deprecated alias for seed_agent_plan."""

        result = get_service().compile_playbook(
            request=request,
            workspace_name=workspace_name,
            attach_output_dir=attach_output_dir,
            attach_name_regex=attach_name_regex,
            policy_profile=policy_profile,
            visibility_mode=visibility_mode,
            follow_job=True,
            download_artifacts=False,
            artifacts_dir="./seedops_artifacts",
            invoked_tool="seedagent_compile_playbook",
        )
        return _json(result)

    @app.tool()
    def seedagent_ops(
        request: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        policy_profile: str = "read_only",
        visibility_mode: str = "runtime_full",
        follow_job: bool = True,
        download_artifacts: bool = False,
        artifacts_dir: str = "./seedops_artifacts",
    ) -> str:
        """Deprecated alias for seed_agent_run."""

        result = get_service().run_ops(
            request=request,
            workspace_name=workspace_name,
            attach_output_dir=attach_output_dir,
            attach_name_regex=attach_name_regex,
            policy_profile=policy_profile,
            visibility_mode=visibility_mode,
            follow_job=follow_job,
            download_artifacts=download_artifacts,
            artifacts_dir=artifacts_dir,
            invoked_tool="seedagent_ops",
        )
        return _json(result)

    @app.tool()
    def seedagent_artifacts_download(
        job_id: str,
        out_dir: str = "./seedops_artifacts",
        limit: int = 200,
        chunk_bytes: int = 65536,
    ) -> str:
        """Deprecated alias for seed_agent_artifacts_download."""

        result = get_service().download_artifacts(
            job_id=job_id,
            out_dir=out_dir,
            limit=limit,
            chunk_bytes=chunk_bytes,
            invoked_tool="seedagent_artifacts_download",
        )
        return _json(result)


register_tools(mcp)
