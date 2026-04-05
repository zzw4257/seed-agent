from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from seedagent_mcp.models import SeedAgentResponseBase


TaskTrack = Literal["security", "troubleshooting", "research"]
TaskStage = Literal["observe", "analyze", "act", "verify"]
PolicyProfile = Literal["read_only", "net_ops", "danger"]

TaskRuntimeStage = Literal[
    "begin",
    "needs_input",
    "awaiting_confirmation",
    "ready",
    "executing",
    "done",
    "error",
]


def utc_now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


class TaskInputSpec(BaseModel):
    id: str = Field(min_length=1)
    question: str = Field(min_length=1)
    required: bool = True
    options: list[str] = Field(default_factory=list)
    reason: str = ""
    pattern: str | None = None


class TaskDefinition(BaseModel):
    task_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    track: TaskTrack
    baseline: str = Field(min_length=1)
    scenario_class: str = "unspecified"
    objective_template: str = Field(min_length=1)
    required_inputs: list[TaskInputSpec] = Field(default_factory=list)
    stages: list[TaskStage] = Field(default_factory=list)
    policy_by_stage: dict[str, PolicyProfile] = Field(default_factory=dict)
    canonical_request_templates: list[str] = Field(default_factory=list)
    fallback_playbooks: list[str] = Field(default_factory=list)
    scale_hints: list[str] = Field(default_factory=list)
    rollback_required: bool = False
    evidence_requirements: list[str] = Field(default_factory=list)
    skill_patterns: list[str] = Field(default_factory=list)
    acceptance_checks: list[str] = Field(default_factory=list)
    report_template: str = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_task(self):
        if not self.stages:
            raise ValueError("stages must not be empty")
        if not self.canonical_request_templates:
            raise ValueError("canonical_request_templates must not be empty")
        for stage in self.stages:
            if stage not in self.policy_by_stage:
                raise ValueError(f"policy_by_stage missing required stage: {stage}")
        return self


class TaskQuestion(BaseModel):
    id: str
    question: str
    required: bool = True
    options: list[str] = Field(default_factory=list)
    reason: str = ""


class TaskSession(BaseModel):
    session_id: str
    task_id: str
    objective: str
    track: str
    stage: TaskRuntimeStage
    collected_inputs: dict[str, Any] = Field(default_factory=dict)
    missing_inputs: list[str] = Field(default_factory=list)
    requires_confirmation: bool = False
    risk_summary: str = ""
    workspace: dict[str, Any] = Field(default_factory=dict)
    policy_profile: str = "read_only"
    execution_refs: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class TaskResponse(SeedAgentResponseBase):
    session: TaskSession | None = None
    questions: list[TaskQuestion] = Field(default_factory=list)
    proposed_plan: dict[str, Any] = Field(default_factory=dict)
    execution: dict[str, Any] = Field(default_factory=dict)
    report_summary: dict[str, Any] = Field(default_factory=dict)
