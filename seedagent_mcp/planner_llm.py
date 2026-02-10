from __future__ import annotations

import json
import os
from typing import Any

from llm.provider import get_completion

from .models import LlmPlannerOutput, WorkspaceAttachHint, WorkspacePlan


class LlmPlannerError(RuntimeError):
    """Raised when the LLM planner cannot produce a valid plan."""


def _extract_json_block(text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        raise LlmPlannerError("LLM planner returned an empty response")
    if raw.startswith("```"):
        chunks = raw.split("```")
        if len(chunks) >= 2:
            candidate = chunks[1]
            if candidate.lstrip().startswith("json"):
                candidate = candidate.lstrip()[4:]
            return candidate.strip()
    return raw


def _build_prompt(*, request: str, policy_profile: str, capabilities: dict[str, Any]) -> str:
    capabilities_json = json.dumps(capabilities or {}, ensure_ascii=False)
    return (
        "You are the SeedAgent OPS planner. "
        "Produce ONLY strict JSON with no markdown.\n"
        "Output schema:\n"
        "{\n"
        "  \"workspace\": {\"name\": \"lab1\", \"attach\": {\"type\": \"compose|labels\", \"output_dir\": \"...\", \"name_regex\": \"...\", \"label_prefix\": \"org.seedsecuritylabs.seedemu.meta.\"} | null},\n"
        "  \"playbook_yaml\": \"<yaml string>\",\n"
        "  \"follow_job\": true,\n"
        "  \"download_artifacts\": false,\n"
        "  \"artifacts_dir\": \"./seedops_artifacts\",\n"
        "  \"notes\": [\"optional notes\"]\n"
        "}\n"
        "Policy profile is "
        f"'{policy_profile}'. Avoid risky/destructive operations for read_only policy.\n"
        "Available SeedOps capabilities (authoritative):\n"
        f"{capabilities_json}\n"
        "User request:\n"
        f"{request}\n"
    )


def compile_llm_plan(
    *,
    request: str,
    workspace_name: str,
    attach_output_dir: str | None,
    attach_name_regex: str | None,
    policy_profile: str,
    capabilities: dict[str, Any],
) -> LlmPlannerOutput:
    """Compile an OPS playbook plan using the configured LLM."""

    messages = [
        {
            "role": "system",
            "content": _build_prompt(
                request=request,
                policy_profile=policy_profile,
                capabilities=capabilities,
            ),
        },
        {"role": "user", "content": "Return JSON now."},
    ]

    try:
        raw = get_completion(messages)
    except Exception as exc:
        raise LlmPlannerError(f"LLM completion failed: {exc}") from exc

    try:
        parsed = json.loads(_extract_json_block(raw))
    except Exception as exc:
        raise LlmPlannerError(f"LLM output is not valid JSON: {exc}") from exc

    try:
        plan = LlmPlannerOutput.model_validate(parsed)
    except Exception as exc:
        raise LlmPlannerError(f"LLM JSON failed schema validation: {exc}") from exc

    # Explicit API arguments override model-generated hints for determinism.
    workspace = WorkspacePlan(name=workspace_name or plan.workspace.name, attach=plan.workspace.attach)
    if attach_output_dir:
        workspace.attach = WorkspaceAttachHint(
            type="compose",
            output_dir=os.path.abspath(str(attach_output_dir)),
        )
    elif attach_name_regex:
        workspace.attach = WorkspaceAttachHint(
            type="labels",
            name_regex=str(attach_name_regex),
        )

    return LlmPlannerOutput(
        workspace=workspace,
        playbook_yaml=plan.playbook_yaml,
        follow_job=bool(plan.follow_job),
        download_artifacts=bool(plan.download_artifacts),
        artifacts_dir=plan.artifacts_dir,
        notes=list(plan.notes or []),
    )
