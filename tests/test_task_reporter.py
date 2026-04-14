from task_engine.models import TaskDefinition, TaskInputSpec, TaskSession
from task_engine.reporter import build_report_summary


def _task() -> TaskDefinition:
    return TaskDefinition(
        task_id="TS_B00_BGP_FLAP_ROOTCAUSE",
        title="BGP Flap Rootcause",
        track="troubleshooting",
        baseline="B00",
        scenario_class="Diagnosis / Maintenance",
        objective_template="locate bgp flap root cause",
        required_inputs=[
            TaskInputSpec(
                id="attach_output_dir",
                question="Provide attach output directory",
                required=True,
                reason="Need runtime target",
            )
        ],
        stages=["observe", "analyze", "act", "verify"],
        policy_by_stage={
            "observe": "read_only",
            "analyze": "read_only",
            "act": "net_ops",
            "verify": "read_only",
        },
        canonical_request_templates=["Attach to {attach_output_dir}; diagnose instability and verify recovery."],
        fallback_playbooks=["examples/agent-missions/playbooks/ts_b00_bgp_flap_rootcause.yaml"],
        scale_hints=["small", "medium"],
        rollback_required=True,
        evidence_requirements=["bgp summary", "post-check verification"],
        skill_patterns=["attach-and-scan", "bgp-health-triage"],
        acceptance_checks=["status == ok"],
        report_template="done",
    )


def test_report_summary_includes_evaluation_fields():
    task = _task()
    session = TaskSession(
        session_id="s1",
        task_id=task.task_id,
        objective="diagnose flap",
        track=task.track,
        stage="done",
        workspace={"name": "lab1", "attach_output_dir": "/tmp/out"},
        policy_profile="net_ops",
    )
    execution = {
        "status": "ok",
        "compiled_plan": {"planner_mode": "llm_primary", "fallback_used": False},
        "summary": {
            "job_id": "job1",
            "job_status": "succeeded",
            "runtime_scale": 7,
            "scale_hint": "small",
            "visibility_mode": "runtime_restricted",
            "attach_type": "compose",
            "allowed_selector": {"asn": [151]},
            "redacted_fields": ["container_name", "node_id", "labels"],
            "selected_scope": {"role": ["BorderRouter"]},
            "selected_scope_reason": "small topology; selector-scoped execution chosen for bounded verification.",
            "action_count": 4,
            "tool_usage_summary": {
                "high_level": {"count": 3, "actions": ["workspace_refresh", "routing_protocol_summary"], "step_ids": ["refresh", "proto", "evidence"]},
                "ops_exec": {"count": 1, "actions": ["ops_exec"], "step_ids": ["probe"]},
                "ops_logs": {"count": 0, "actions": [], "step_ids": []},
                "routing": {"count": 1, "actions": ["routing_protocol_summary"], "step_ids": ["proto"]},
                "risky": {"count": 1, "actions": ["ops_exec"], "step_ids": ["probe"]},
            },
            "ops_exec_count": 1,
            "high_level_action_count": 3,
            "risky_action_count": 1,
            "dashboard_reachability": {"status": "verified_by_runtime_probe", "step_ids": ["probe"], "finished": ["probe"], "failed": []},
            "backend_counts": {"bird": 2, "frr": 1},
            "rollback_status": "verified",
            "verification_status": "verified",
            "latency_seconds": 1.23,
            "artifact_count": 2,
            "downloaded_count": 1,
            "environment_snapshot": {"attach": {"type": "compose", "output_dir": "/tmp/out"}},
            "unresolved_issues": [],
        },
    }

    summary = build_report_summary(task=task, session=session, execution=execution, decisions=[{"event": "begin"}])
    assert summary["scenario_class"] == "Diagnosis / Maintenance"
    assert summary["rollback_required"] is True
    assert summary["verification_status"] == "verified"
    assert summary["evaluation_results"]["attach_success"] is True
    assert summary["visibility_mode"] == "runtime_restricted"
    assert summary["attach_type"] == "compose"
    assert summary["allowed_selector"] == {"asn": [151]}
    assert summary["ops_exec_count"] == 1
    assert summary["dashboard_reachability"]["status"] == "verified_by_runtime_probe"
    assert summary["selected_scope"] == {"role": ["BorderRouter"]}
    assert summary["artifact_count"] == 2
