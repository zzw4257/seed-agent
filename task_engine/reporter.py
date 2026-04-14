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
        "scenario_class": task.scenario_class,
        "session_id": session.session_id,
        "stage": session.stage,
        "policy_profile": session.policy_profile,
        "workspace": session.workspace,
        "status": str(run.get("status") or "ok"),
        "job_id": summary.get("job_id"),
        "job_status": summary.get("job_status"),
        "planner_mode": compiled_plan.get("planner_mode"),
        "fallback_used": bool(compiled_plan.get("fallback_used", False)),
        "runtime_scale": summary.get("runtime_scale"),
        "scale_hint": summary.get("scale_hint"),
        "visibility_mode": summary.get("visibility_mode") or session.workspace.get("visibility_mode"),
        "attach_type": summary.get("attach_type"),
        "allowed_selector": summary.get("allowed_selector", {}),
        "redacted_fields": summary.get("redacted_fields", []),
        "selected_scope": summary.get("selected_scope"),
        "selected_scope_reason": summary.get("selected_scope_reason"),
        "action_count": summary.get("action_count"),
        "tool_usage_summary": summary.get("tool_usage_summary", {}),
        "ops_exec_count": summary.get("ops_exec_count", 0),
        "high_level_action_count": summary.get("high_level_action_count", 0),
        "risky_action_count": summary.get("risky_action_count"),
        "dashboard_reachability": summary.get("dashboard_reachability"),
        "backend_counts": summary.get("backend_counts", {}),
        "rollback_required": bool(task.rollback_required),
        "rollback_status": summary.get("rollback_status"),
        "verification_status": summary.get("verification_status"),
        "latency_seconds": summary.get("latency_seconds"),
        "artifact_count": summary.get("artifact_count", 0),
        "downloaded_count": summary.get("downloaded_count", 0),
        "evidence_requirements": list(task.evidence_requirements),
        "evaluation_results": {
            "attach_success": bool(summary.get("environment_snapshot", {}).get("attach")),
            "planner_mode": compiled_plan.get("planner_mode"),
            "verification_status": summary.get("verification_status"),
            "rollback_status": summary.get("rollback_status"),
            "artifact_count": summary.get("artifact_count", 0),
            "visibility_mode": summary.get("visibility_mode") or session.workspace.get("visibility_mode"),
            "ops_exec_count": summary.get("ops_exec_count", 0),
            "dashboard_reachability": summary.get("dashboard_reachability"),
        },
        "unresolved_issues": summary.get("unresolved_issues", []),
        "decision_count": len(decisions),
    }
