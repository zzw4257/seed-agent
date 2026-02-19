from __future__ import annotations

import re
from typing import Any

from .models import TaskDefinition, TaskQuestion


APPROVAL_TOKEN_DYNAMIC = "YES_RUN_DYNAMIC_FAULTS"

_POLICY_RANK = {
    "read_only": 0,
    "net_ops": 1,
    "danger": 2,
}

_ATTACH_HINTS = (
    "attach",
    "attached",
    "running network",
    "already running",
    "运行中",
    "接管",
)

_RISK_HINTS = (
    "inject_fault",
    "fault",
    "packet loss",
    "latency",
    "kill process",
    "route add",
    "route del",
    "ip link down",
    "注入故障",
    "丢包",
    "时延",
)


def highest_policy_profile(task: TaskDefinition) -> str:
    required = "read_only"
    max_rank = -1
    for stage in task.stages:
        profile = str(task.policy_by_stage.get(stage, "read_only"))
        rank = _POLICY_RANK.get(profile, 0)
        if rank > max_rank:
            max_rank = rank
            required = profile
    return required


def _missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and not value.strip():
        return True
    return False


def build_questions(task: TaskDefinition, collected_inputs: dict[str, Any], objective: str) -> tuple[list[TaskQuestion], list[str]]:
    questions: list[TaskQuestion] = []
    missing_inputs: list[str] = []

    for spec in task.required_inputs:
        value = collected_inputs.get(spec.id)
        if spec.required and _missing(value):
            missing_inputs.append(spec.id)
            questions.append(
                TaskQuestion(
                    id=spec.id,
                    question=spec.question,
                    required=spec.required,
                    options=list(spec.options),
                    reason=spec.reason,
                )
            )
            continue
        if spec.pattern and isinstance(value, str):
            try:
                if not re.search(spec.pattern, value):
                    missing_inputs.append(spec.id)
                    questions.append(
                        TaskQuestion(
                            id=spec.id,
                            question=spec.question,
                            required=spec.required,
                            options=list(spec.options),
                            reason=spec.reason or f"value does not match pattern: {spec.pattern}",
                        )
                    )
            except re.error:
                continue

    objective_l = (objective or "").lower()
    needs_attach = any(token in objective_l for token in _ATTACH_HINTS)
    has_attach_output = not _missing(collected_inputs.get("attach_output_dir"))
    has_attach_regex = not _missing(collected_inputs.get("attach_name_regex"))
    if needs_attach and not (has_attach_output or has_attach_regex):
        if "attach_output_dir" not in missing_inputs and "attach_name_regex" not in missing_inputs:
            missing_inputs.append("attach_output_dir")
            questions.append(
                TaskQuestion(
                    id="attach_output_dir",
                    question="Provide attach_output_dir for the running network output.",
                    required=True,
                    options=[],
                    reason="attach target is required for online operations",
                )
            )

    return questions, missing_inputs


def evaluate_hitl(task: TaskDefinition, collected_inputs: dict[str, Any], objective: str) -> dict[str, Any]:
    questions, missing_inputs = build_questions(task, collected_inputs, objective)
    policy_profile = highest_policy_profile(task)

    objective_l = (objective or "").lower()
    objective_risky = any(token in objective_l for token in _RISK_HINTS)

    requires_confirmation = policy_profile != "read_only"
    risk_summary = ""
    if requires_confirmation:
        risk_summary = (
            f"Task requires elevated policy '{policy_profile}' for stage transitions "
            f"{', '.join(task.stages)}."
        )
    elif objective_risky:
        requires_confirmation = True
        risk_summary = "Objective contains risky intent and requires explicit confirmation."

    return {
        "questions": questions,
        "missing_inputs": missing_inputs,
        "policy_profile": policy_profile,
        "requires_confirmation": requires_confirmation and len(missing_inputs) == 0,
        "risk_summary": risk_summary,
    }

