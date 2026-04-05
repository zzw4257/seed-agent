from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


PlannerMode = Literal["llm_primary", "template_fallback"]
SeedAgentStatus = Literal["ok", "needs_input", "awaiting_confirmation", "blocked", "upstream_error", "timeout", "error"]
VisibilityMode = Literal["runtime_full", "runtime_restricted"]


class SeedAgentResponseBase(BaseModel):
    request_id: str
    status: SeedAgentStatus
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    api_version: str = "seed_agent.v2"
    service_surface: str = "seed_agent_mcp"
    agent_core: str = "seed-agent"
    canonical_tool: str = ""
    deprecated_alias_used: bool = False
    deprecations: list[str] = Field(default_factory=list)


class WorkspaceAttachHint(BaseModel):
    type: Literal["compose", "labels"]
    output_dir: str | None = None
    name_regex: str | None = None
    label_prefix: str = "org.seedsecuritylabs.seedemu.meta."

    @model_validator(mode="after")
    def _validate_attach(self):
        if self.type == "compose" and not self.output_dir:
            raise ValueError("workspace.attach.type=compose requires output_dir")
        if self.type == "labels" and not self.name_regex:
            raise ValueError("workspace.attach.type=labels requires name_regex")
        return self


class WorkspacePlan(BaseModel):
    name: str = Field(default="lab1", min_length=1)
    attach: WorkspaceAttachHint | None = None


class LlmPlannerOutput(BaseModel):
    workspace: WorkspacePlan = Field(default_factory=WorkspacePlan)
    playbook_yaml: str = Field(min_length=1)
    follow_job: bool = True
    download_artifacts: bool = False
    artifacts_dir: str = "./seedops_artifacts"
    notes: list[str] = Field(default_factory=list)


class CompiledPlanResponse(SeedAgentResponseBase):
    planner_mode: PlannerMode | None = None
    playbook_yaml: str | None = None
    workspace: WorkspacePlan | None = None
    policy: dict[str, Any] = Field(default_factory=dict)
    fallback_used: bool = False
    follow_job: bool = True
    download_artifacts: bool = False
    artifacts_dir: str = "./seedops_artifacts"
    notes: list[str] = Field(default_factory=list)


class PolicyCheckResponse(SeedAgentResponseBase):
    command: str
    policy_profile: str
    allowed: bool
    reason: str
    requires_confirmation: bool = False


class OpsRunResponse(SeedAgentResponseBase):
    compiled_plan: CompiledPlanResponse | None = None
    job: dict[str, Any] = Field(default_factory=dict)
    artifacts: dict[str, Any] = Field(default_factory=dict)
    summary: dict[str, Any] = Field(default_factory=dict)


class ArtifactsDownloadResponse(SeedAgentResponseBase):
    job_id: str
    out_dir: str
    downloaded: list[dict[str, Any]] = Field(default_factory=list)
