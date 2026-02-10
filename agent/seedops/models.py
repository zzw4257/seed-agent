from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class SeedOpsAttachPlan(BaseModel):
    type: Literal["compose", "labels"]

    # compose
    output_dir: str | None = None

    # labels
    name_regex: str | None = None
    label_prefix: str = "org.seedsecuritylabs.seedemu.meta."

    @model_validator(mode="after")
    def _validate_attach(self):
        if self.type == "compose":
            if not self.output_dir:
                raise ValueError("attach.type=compose requires output_dir")
        if self.type == "labels":
            if not self.name_regex:
                raise ValueError("attach.type=labels requires name_regex")
        return self


class SeedOpsWorkspacePlan(BaseModel):
    name: str = Field(default="lab1", min_length=1)
    attach: SeedOpsAttachPlan | None = None


class SeedOpsPlan(BaseModel):
    """Structured plan for SeedOps execution.

    The agent will:
    - ensure workspace exists (create if missing)
    - optionally attach (compose/labels)
    - validate + run playbook_yaml
    - optionally follow job until terminal status
    - optionally download artifacts
    """

    workspace: SeedOpsWorkspacePlan = Field(default_factory=SeedOpsWorkspacePlan)
    playbook_yaml: str = Field(min_length=1)

    follow_job: bool = True
    download_artifacts: bool = False
    artifacts_dir: str = "./seedops_artifacts"

    # Optional user notes (not executed)
    notes: str | None = None

    # Extra knobs for executor behavior (e.g. polling interval)
    executor: dict[str, Any] = Field(default_factory=dict)

