"""SeedAgent MCP convenience wrapper."""

from __future__ import annotations

import json
import warnings
from dataclasses import dataclass
from typing import Any, Dict

from .client import get_client


class SeedAgentApiError(RuntimeError):
    pass


def _parse_json(text: str) -> Dict[str, Any]:
    try:
        data = json.loads(text)
    except Exception as exc:
        raise SeedAgentApiError(f"Expected JSON from SeedAgent tool, got: {text[:200]!r}") from exc
    if not isinstance(data, dict):
        raise SeedAgentApiError("SeedAgent tool returned non-object JSON")
    return data


@dataclass
class SeedAgentAPI:
    client: Any = None

    def __post_init__(self) -> None:
        if self.client is None:
            self.client = get_client()

    def call_json(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        out = self.client.call_tool(tool_name, arguments)
        data = _parse_json(out)
        status = str(data.get("status") or "")
        if status and status not in {
            "ok",
            "needs_input",
            "awaiting_confirmation",
            "blocked",
            "timeout",
            "upstream_error",
            "error",
        }:
            raise SeedAgentApiError(f"Invalid SeedAgent status: {status}")
        return data

    def seed_agent_policy_check(self, command: str, policy_profile: str = "read_only") -> Dict[str, Any]:
        return self.call_json("seed_agent_policy_check", {"command": command, "policy_profile": policy_profile})

    def seed_agent_plan(
        self,
        request: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        policy_profile: str = "read_only",
        visibility_mode: str = "runtime_full",
    ) -> Dict[str, Any]:
        args = {
            "request": request,
            "workspace_name": workspace_name,
            "attach_output_dir": attach_output_dir,
            "attach_name_regex": attach_name_regex,
            "policy_profile": policy_profile,
            "visibility_mode": visibility_mode,
        }
        return self.call_json("seed_agent_plan", args)

    def seed_agent_run(
        self,
        request: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        policy_profile: str = "read_only",
        visibility_mode: str = "runtime_full",
        follow_job: bool = True,
        download_artifacts: bool = False,
        artifacts_dir: str = "./seedops_artifacts",
    ) -> Dict[str, Any]:
        args = {
            "request": request,
            "workspace_name": workspace_name,
            "attach_output_dir": attach_output_dir,
            "attach_name_regex": attach_name_regex,
            "policy_profile": policy_profile,
            "visibility_mode": visibility_mode,
            "follow_job": bool(follow_job),
            "download_artifacts": bool(download_artifacts),
            "artifacts_dir": artifacts_dir,
        }
        return self.call_json("seed_agent_run", args)

    def seed_agent_artifacts_download(
        self,
        job_id: str,
        out_dir: str = "./seedops_artifacts",
        limit: int = 200,
        chunk_bytes: int = 65536,
    ) -> Dict[str, Any]:
        args = {
            "job_id": job_id,
            "out_dir": out_dir,
            "limit": int(limit),
            "chunk_bytes": int(chunk_bytes),
        }
        return self.call_json("seed_agent_artifacts_download", args)

    def seed_agent_task_catalog(self, track: str = "all", baseline: str = "all") -> Dict[str, Any]:
        return self.call_json(
            "seed_agent_task_catalog",
            {
                "track": track,
                "baseline": baseline,
            },
        )

    def seed_agent_task_begin(
        self,
        task_id: str,
        objective: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        context_json: str = "{}",
        visibility_mode: str = "runtime_full",
    ) -> Dict[str, Any]:
        return self.call_json(
            "seed_agent_task_begin",
            {
                "task_id": task_id,
                "objective": objective,
                "workspace_name": workspace_name,
                "attach_output_dir": attach_output_dir,
                "attach_name_regex": attach_name_regex,
                "context_json": context_json,
                "visibility_mode": visibility_mode,
            },
        )

    def seed_agent_task_reply(self, session_id: str, answers_json: str) -> Dict[str, Any]:
        return self.call_json(
            "seed_agent_task_reply",
            {
                "session_id": session_id,
                "answers_json": answers_json,
            },
        )

    def seed_agent_task_execute(
        self,
        session_id: str,
        approval_token: str | None = None,
        follow_job: bool = True,
        download_artifacts: bool = False,
        artifacts_dir: str = "./seedops_artifacts",
    ) -> Dict[str, Any]:
        return self.call_json(
            "seed_agent_task_execute",
            {
                "session_id": session_id,
                "approval_token": approval_token,
                "follow_job": bool(follow_job),
                "download_artifacts": bool(download_artifacts),
                "artifacts_dir": artifacts_dir,
            },
        )

    def seed_agent_task_status(self, session_id: str) -> Dict[str, Any]:
        return self.call_json(
            "seed_agent_task_status",
            {
                "session_id": session_id,
            },
        )

    def seedagent_policy_check(self, command: str, policy_profile: str = "read_only") -> Dict[str, Any]:
        warnings.warn(
            "seedagent_policy_check() is deprecated; use seed_agent_policy_check()",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.seed_agent_policy_check(command=command, policy_profile=policy_profile)

    def seedagent_compile_playbook(
        self,
        request: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        policy_profile: str = "read_only",
        visibility_mode: str = "runtime_full",
    ) -> Dict[str, Any]:
        warnings.warn(
            "seedagent_compile_playbook() is deprecated; use seed_agent_plan()",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.seed_agent_plan(
            request=request,
            workspace_name=workspace_name,
            attach_output_dir=attach_output_dir,
            attach_name_regex=attach_name_regex,
            policy_profile=policy_profile,
            visibility_mode=visibility_mode,
        )

    def seedagent_ops(
        self,
        request: str,
        workspace_name: str = "lab1",
        attach_output_dir: str | None = None,
        attach_name_regex: str | None = None,
        policy_profile: str = "read_only",
        visibility_mode: str = "runtime_full",
        follow_job: bool = True,
        download_artifacts: bool = False,
        artifacts_dir: str = "./seedops_artifacts",
    ) -> Dict[str, Any]:
        warnings.warn(
            "seedagent_ops() is deprecated; use seed_agent_run()",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.seed_agent_run(
            request=request,
            workspace_name=workspace_name,
            attach_output_dir=attach_output_dir,
            attach_name_regex=attach_name_regex,
            policy_profile=policy_profile,
            visibility_mode=visibility_mode,
            follow_job=follow_job,
            download_artifacts=download_artifacts,
            artifacts_dir=artifacts_dir,
        )

    def seedagent_artifacts_download(
        self,
        job_id: str,
        out_dir: str = "./seedops_artifacts",
        limit: int = 200,
        chunk_bytes: int = 65536,
    ) -> Dict[str, Any]:
        warnings.warn(
            "seedagent_artifacts_download() is deprecated; use seed_agent_artifacts_download()",
            DeprecationWarning,
            stacklevel=2,
        )
        return self.seed_agent_artifacts_download(
            job_id=job_id,
            out_dir=out_dir,
            limit=limit,
            chunk_bytes=chunk_bytes,
        )
