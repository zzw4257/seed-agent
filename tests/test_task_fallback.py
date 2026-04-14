import json
from pathlib import Path

import yaml

from seedagent_mcp.models import LlmPlannerOutput, WorkspaceAttachHint, WorkspacePlan
from seedagent_mcp.service import SeedAgentService


class FakeSeedOpsAPIInvalidLlmPlan:
    def __init__(self):
        self.workspaces = []

    def seedops_capabilities(self):
        return {
            "playbook_version": 1,
            "supported_actions": [
                "workspace_refresh",
                "routing_bgp_summary",
                "inventory_list_nodes",
                "ops_logs",
                "ops_exec",
            ],
        }

    def workspace_list(self):
        return {"workspaces": list(self.workspaces)}

    def workspace_create(self, name: str):
        workspace = {"workspace_id": "ws1", "name": name, "attach_type": ""}
        self.workspaces.append(workspace)
        return workspace

    def workspace_attach_compose(self, workspace_id: str, output_dir: str):
        return {"attached": True, "workspace_id": workspace_id, "output_dir": output_dir}

    def workspace_attach_labels(self, workspace_id: str, name_regex: str, label_prefix: str = "org.seedsecuritylabs.seedemu.meta."):
        return {"attached": True, "workspace_id": workspace_id, "name_regex": name_regex, "label_prefix": label_prefix}

    def workspace_refresh(self, workspace_id: str):
        return {
            "workspace_id": workspace_id,
            "counts": {"containers_seen": 1, "nodes_parsed": 1, "missing_containers": 0},
            "roles": {"Host": 1},
        }

    def inventory_list_nodes(self, workspace_id: str, selector=None):
        return {"nodes": [{"node_id": "mail", "asn": 150, "role": "Host", "classes": ["MailServer"]}]}

    def playbook_validate(self, playbook_yaml: str):
        if "name: llm_plan" in playbook_yaml:
            return {"valid": False, "error": "inject_fault requires fault_type"}
        return {"valid": True, "playbook": {"yaml_len": len(playbook_yaml)}}

    def playbook_run(self, workspace_id: str, playbook_yaml: str):
        return {"job_id": "job1", "status": "queued", "workspace_id": workspace_id}

    def job_get(self, job_id: str):
        return {"job": {"job_id": job_id, "status": "succeeded"}}

    def job_steps_list(self, job_id: str, since_step_id: int = 0, limit: int = 200):
        return {"steps": [{"job_id": job_id, "step_id": 1}]}

    def artifacts_list(self, job_id: str, limit: int = 200):
        return {"artifacts": [{"artifact_id": "a1", "name": "summary.json", "job_id": job_id}]}


def _llm_invalid_plan(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "version: 1\n"
            "name: llm_plan\n"
            "defaults:\n"
            "  selector: {}\n"
            "steps:\n"
            "  - action: inject_fault\n"
            "    id: bad\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm-invalid"],
    )


def _write_read_only_task(path: Path) -> None:
    path.write_text(
        "\n".join(
            [
                "task_id: TS_B29_MAIL_REACHABILITY_DEBUG",
                "title: Mail Reachability Debug",
                "track: troubleshooting",
                "baseline: B29",
                "objective_template: debug mail reachability",
                "required_inputs:",
                "  - id: attach_output_dir",
                "    question: provide running output dir",
                "    required: true",
                "    reason: need online environment",
                "  - id: source_node",
                "    question: source node",
                "    required: true",
                "    reason: need source endpoint",
                "  - id: destination_node",
                "    question: destination node",
                "    required: true",
                "    reason: need destination endpoint",
                "stages: [observe, analyze, verify]",
                "policy_by_stage:",
                "  observe: read_only",
                "  analyze: read_only",
                "  verify: read_only",
                "canonical_request_templates:",
                "  - \"Attach to {attach_output_dir}; diagnose mail reachability from {source_node} to {destination_node}; collect BGP and mail logs.\"",
                "fallback_playbooks:",
                "  - examples/agent-missions/playbooks/ts_b29_mail_reachability_debug.yaml",
                "acceptance_checks:",
                "  - \"status == ok\"",
                "report_template: \"Task {task_id} completed\"",
            ]
        ),
        encoding="utf-8",
    )


def test_task_execute_keeps_service_fallback_behavior(tmp_path: Path, monkeypatch):
    task_dir = tmp_path / "tasks"
    task_dir.mkdir()
    _write_read_only_task(task_dir / "task.yaml")
    monkeypatch.setenv("SEED_AGENT_TASKS_DIR", str(task_dir))
    monkeypatch.setenv("SEED_AGENT_TASK_DB", str(tmp_path / "task_sessions.db"))

    service = SeedAgentService(
        api_factory=FakeSeedOpsAPIInvalidLlmPlan,
        llm_planner=_llm_invalid_plan,
    )

    begin = service.task_begin(
        task_id="TS_B29_MAIL_REACHABILITY_DEBUG",
        objective="attach and diagnose mail reachability",
        workspace_name="lab1",
        attach_output_dir="examples/internet/B29_email_dns/output",
        attach_name_regex=None,
        context_json=json.dumps({"source_node": "as151/host_0", "destination_node": "as202/dns-auth-gmail"}),
        invoked_tool="seed_agent_task_begin",
    )
    assert begin["status"] == "ok"
    session_id = begin["session"]["session_id"]

    execute = service.task_execute(
        session_id=session_id,
        approval_token=None,
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        invoked_tool="seed_agent_task_execute",
    )

    assert execute["status"] == "ok"
    run_payload = execute["execution"]
    assert run_payload["compiled_plan"]["planner_mode"] == "template_fallback"
    assert run_payload["compiled_plan"]["fallback_used"] is True
    parsed = yaml.safe_load(run_payload["compiled_plan"]["playbook_yaml"])
    assert parsed["name"] == "ts_b29_mail_reachability_debug"
    assert parsed["defaults"]["selector"] == {
        "node_id": ["as151/host_0", "as202/dns-auth-gmail"],
        "role": ["Host"],
    }
    actions = [step.get("action") for step in parsed.get("steps", [])]
    assert "ops_logs" in actions
    assert "routing_bgp_summary" in actions
    assert "capture_evidence" not in actions
    warnings = list(run_payload.get("warnings") or []) + list(
        (run_payload.get("compiled_plan") or {}).get("warnings") or []
    )
    assert any("validation" in warning.lower() or "fallback" in warning.lower() for warning in warnings)
    notes = list((run_payload.get("compiled_plan") or {}).get("notes") or [])
    assert any("Task-scoped fallback playbook" in note for note in notes)
