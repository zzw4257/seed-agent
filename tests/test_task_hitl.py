from task_engine.hitl import evaluate_hitl, highest_policy_profile
from task_engine.models import TaskDefinition, TaskInputSpec


def _task_definition() -> TaskDefinition:
    return TaskDefinition(
        task_id="RS_B29_FAULT_IMPACT_ABLATION",
        title="Fault Impact Ablation",
        track="research",
        baseline="B29",
        objective_template="run ablation study",
        required_inputs=[
            TaskInputSpec(
                id="attach_output_dir",
                question="Provide attach output directory",
                required=True,
                reason="Need a running network target",
            ),
            TaskInputSpec(
                id="fault_target",
                question="Target router name",
                required=True,
                reason="Need an explicit experiment target",
            ),
        ],
        stages=["observe", "analyze", "act", "verify"],
        policy_by_stage={
            "observe": "read_only",
            "analyze": "read_only",
            "act": "net_ops",
            "verify": "read_only",
        },
        canonical_request_templates=[
            "Attach to {attach_output_dir}; inject latency on {fault_target}; rollback and verify."
        ],
        fallback_playbooks=["examples/agent-missions/playbooks/rs_b29_fault_impact_ablation.yaml"],
        acceptance_checks=["status == ok"],
        report_template="done",
    )


def test_highest_policy_profile():
    task = _task_definition()
    assert highest_policy_profile(task) == "net_ops"


def test_evaluate_hitl_missing_inputs_and_confirmation():
    task = _task_definition()
    hitl = evaluate_hitl(task, collected_inputs={}, objective="Attach and run latency injection")
    assert hitl["missing_inputs"]
    assert any(question.id == "attach_output_dir" for question in hitl["questions"])
    assert hitl["requires_confirmation"] is False

    hitl2 = evaluate_hitl(
        task,
        collected_inputs={"attach_output_dir": "/tmp/b29", "fault_target": "as150/router0"},
        objective="Attach and run latency injection",
    )
    assert hitl2["missing_inputs"] == []
    assert hitl2["requires_confirmation"] is True
    assert "net_ops" in hitl2["risk_summary"]

