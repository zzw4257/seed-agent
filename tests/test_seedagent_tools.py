from pathlib import Path

from seedagent_mcp.models import LlmPlannerOutput, WorkspaceAttachHint, WorkspacePlan
from seedagent_mcp.service import SeedAgentService


class FakeSeedOpsAPI:
    def __init__(self, *, terminal_status: str = "succeeded"):
        self.terminal_status = terminal_status
        self.workspaces = []
        self.playbook_run_called = False

    def seedops_capabilities(self):
        return {
            "playbook_version": 1,
            "supported_actions": [
                "workspace_refresh",
                "inventory_list_nodes",
                "ops_logs",
                "routing_bgp_summary",
                "capture_evidence",
                "pcap_capture",
                "sleep",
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

    def playbook_validate(self, playbook_yaml: str):
        return {"valid": True, "playbook": {"yaml_len": len(playbook_yaml)}}

    def playbook_run(self, workspace_id: str, playbook_yaml: str):
        self.playbook_run_called = True
        return {"job_id": "job1", "status": "queued", "workspace_id": workspace_id}

    def job_get(self, job_id: str):
        return {"job": {"job_id": job_id, "status": self.terminal_status}}

    def job_steps_list(self, job_id: str, since_step_id: int = 0, limit: int = 200):
        return {"steps": [{"job_id": job_id, "step_id": 1}]}

    def artifacts_list(self, job_id: str, limit: int = 200):
        return {
            "artifacts": [
                {
                    "artifact_id": "a1",
                    "name": "result.json",
                    "job_id": job_id,
                }
            ]
        }

    def download_artifact(self, artifact_id: str, *, out_path: str, chunk_bytes: int = 65536):
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"{}")
        return {"artifact_id": artifact_id, "out_path": str(p), "bytes_written": 2, "chunk_bytes": chunk_bytes}


class FakeSeedOpsAPIInvalidLlmPlan(FakeSeedOpsAPI):
    def playbook_validate(self, playbook_yaml: str):
        if "name: llm_plan" in playbook_yaml:
            return {"valid": False, "error": "inject_fault requires fault_type"}
        return super().playbook_validate(playbook_yaml)


def _llm_safe_plan(**kwargs):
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
            "  - action: workspace_refresh\n"
            "    id: refresh\n"
            "  - action: routing_bgp_summary\n"
            "    id: bgp\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm"],
    )


def test_seedagent_policy_check_blocks_risky_command():
    service = SeedAgentService(api_factory=FakeSeedOpsAPI)
    result = service.policy_check(
        command="ip route add 10.0.0.0/24 via 10.0.0.1",
        policy_profile="read_only",
        invoked_tool="seed_agent_policy_check",
    )
    assert result["status"] == "blocked"
    assert result["allowed"] is False
    assert result["canonical_tool"] == "seed_agent_policy_check"
    assert result["deprecated_alias_used"] is False


def test_seedagent_ops_success(tmp_path: Path):
    api = FakeSeedOpsAPI(terminal_status="succeeded")
    service = SeedAgentService(api_factory=lambda: api, llm_planner=_llm_safe_plan)

    result = service.run_ops(
        request="attach and summarize bgp",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="read_only",
        follow_job=True,
        download_artifacts=True,
        artifacts_dir=str(tmp_path),
        invoked_tool="seed_agent_run",
    )

    assert result["status"] == "ok"
    assert result["summary"]["job_status"] == "succeeded"
    assert result["summary"]["downloaded_count"] == 1
    assert result["canonical_tool"] == "seed_agent_run"
    assert result["deprecated_alias_used"] is False


def test_seedagent_ops_blocks_risky_request_without_execution():
    api = FakeSeedOpsAPI(terminal_status="succeeded")
    service = SeedAgentService(api_factory=lambda: api, llm_planner=_llm_safe_plan)

    result = service.run_ops(
        request="Inject fault by killing process on routers",
        workspace_name="lab1",
        policy_profile="read_only",
        invoked_tool="seedagent_ops",
    )

    assert result["status"] == "blocked"
    assert api.playbook_run_called is False
    assert result["canonical_tool"] == "seed_agent_run"
    assert result["deprecated_alias_used"] is True
    assert result["deprecations"]


def test_seedagent_ops_upstream_error_when_api_init_fails():
    def failing_factory():
        raise RuntimeError("upstream unavailable")

    service = SeedAgentService(api_factory=failing_factory, llm_planner=_llm_safe_plan)
    result = service.run_ops(
        request="summarize bgp",
        workspace_name="lab1",
        policy_profile="read_only",
        invoked_tool="seed_agent_run",
    )
    assert result["status"] == "upstream_error"
    assert result["canonical_tool"] == "seed_agent_run"


def test_seedagent_artifacts_download(tmp_path: Path):
    api = FakeSeedOpsAPI()
    service = SeedAgentService(api_factory=lambda: api, llm_planner=_llm_safe_plan)

    result = service.download_artifacts(
        job_id="job1",
        out_dir=str(tmp_path),
        limit=10,
        chunk_bytes=1024,
        invoked_tool="seedagent_artifacts_download",
    )
    assert result["status"] == "ok"
    assert len(result["downloaded"]) == 1
    assert result["canonical_tool"] == "seed_agent_artifacts_download"
    assert result["deprecated_alias_used"] is True


def test_seedagent_ops_auto_fallback_when_llm_plan_validation_fails(tmp_path: Path):
    api = FakeSeedOpsAPIInvalidLlmPlan(terminal_status="succeeded")
    service = SeedAgentService(api_factory=lambda: api, llm_planner=_llm_safe_plan)

    result = service.run_ops(
        request="attach and summarize bgp",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="read_only",
        follow_job=True,
        download_artifacts=True,
        artifacts_dir=str(tmp_path),
        invoked_tool="seed_agent_run",
    )

    assert result["status"] == "ok"
    assert result["summary"]["job_status"] == "succeeded"
    assert result["compiled_plan"]["planner_mode"] == "template_fallback"
    assert result["compiled_plan"]["fallback_used"] is True
    assert any("seedops validation" in warning.lower() for warning in result["warnings"])
    assert api.playbook_run_called is True
