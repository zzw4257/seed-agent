from __future__ import annotations

from typing import Any

from .models import TaskDefinition, TaskSession


def build_report_summary(
    *,
    task: TaskDefinition,
    session: TaskSession,
    execution: dict[str, Any] | None,
    decisions: list[dict[str, Any]],
) -> dict[str, Any]:
    run = execution or {}
    compiled_plan = run.get("compiled_plan") if isinstance(run, dict) else {}
    if not isinstance(compiled_plan, dict):
        compiled_plan = {}
    summary = run.get("summary") if isinstance(run, dict) else {}
    if not isinstance(summary, dict):
        summary = {}

    return {
        "task_id": task.task_id,
        "title": task.title,
        "track": task.track,
        "baseline": task.baseline,
        "session_id": session.session_id,
        "stage": session.stage,
        "policy_profile": session.policy_profile,
        "workspace": session.workspace,
        "status": str(run.get("status") or "ok"),
        "job_id": summary.get("job_id"),
        "job_status": summary.get("job_status"),
        "planner_mode": compiled_plan.get("planner_mode"),
        "fallback_used": bool(compiled_plan.get("fallback_used", False)),
        "artifact_count": summary.get("artifact_count", 0),
        "downloaded_count": summary.get("downloaded_count", 0),
        "decision_count": len(decisions),
    }

