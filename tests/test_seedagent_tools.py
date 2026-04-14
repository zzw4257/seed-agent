from pathlib import Path
import sys

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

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

    def workspace_get(self, workspace_id: str):
        for workspace in self.workspaces:
            if str(workspace.get("workspace_id")) != str(workspace_id):
                continue
            attach_type = str(workspace.get("attach_type") or "")
            if attach_type == "compose":
                return {
                    "workspace": {"workspace_id": workspace_id, "name": workspace.get("name"), "attach_type": "compose"},
                    "attach_config": {
                        "output_dir": "/tmp/output",
                        "container_names": ["r0", "h0"],
                        "label_prefix": "org.seedsecuritylabs.seedemu.meta.",
                    },
                }
            if attach_type == "labels":
                return {
                    "workspace": {"workspace_id": workspace_id, "name": workspace.get("name"), "attach_type": "labels"},
                    "attach_config": {
                        "name_regex": "seed.*",
                        "label_prefix": "org.seedsecuritylabs.seedemu.meta.",
                    },
                }
            return {
                "workspace": {"workspace_id": workspace_id, "name": workspace.get("name"), "attach_type": attach_type},
                "attach_config": {},
            }
        raise AssertionError(f"unknown workspace: {workspace_id}")

    def workspace_attach_compose(self, workspace_id: str, output_dir: str):
        return {"attached": True, "workspace_id": workspace_id, "output_dir": output_dir}

    def workspace_attach_labels(self, workspace_id: str, name_regex: str, label_prefix: str = "org.seedsecuritylabs.seedemu.meta."):
        return {"attached": True, "workspace_id": workspace_id, "name_regex": name_regex, "label_prefix": label_prefix}

    def workspace_get_visibility(self, workspace_id: str):
        return {
            "workspace_id": workspace_id,
            "allowed_selector": {},
            "redacted_fields": ["container_name", "node_id", "labels"],
        }

    def workspace_refresh(self, workspace_id: str):
        return {
            "workspace_id": workspace_id,
            "counts": {"containers_seen": 2, "nodes_parsed": 2, "missing_containers": 0},
            "roles": {"BorderRouter": 1, "Host": 1},
        }

    def inventory_list_nodes(self, workspace_id: str, selector=None):
        return {
            "nodes": [
                {"node_id": "as100/router0", "asn": 100, "role": "BorderRouter", "classes": ["Routing"]},
                {"node_id": "as100/host0", "asn": 100, "role": "Host", "classes": ["WebService"]},
            ]
        }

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


class FakeSeedOpsAPIRestartThenRecover(FakeSeedOpsAPI):
    def __init__(self):
        super().__init__(terminal_status="succeeded")
        self.run_count = 0

    def playbook_run(self, workspace_id: str, playbook_yaml: str):
        self.playbook_run_called = True
        self.run_count += 1
        return {"job_id": f"job{self.run_count}", "status": "queued", "workspace_id": workspace_id}

    def job_get(self, job_id: str):
        if job_id == "job1":
            return {"job": {"job_id": job_id, "status": "interrupted", "message": "server restarted"}}
        return {"job": {"job_id": job_id, "status": "succeeded"}}


class FakeSeedOpsAPIStrictPrefixValidation(FakeSeedOpsAPI):
    def playbook_validate(self, playbook_yaml: str):
        parsed = yaml.safe_load(playbook_yaml) or {}
        for step in parsed.get("steps", []) or []:
            if not isinstance(step, dict):
                continue
            action = step.get("action")
            if action in {"bgp_announce_prefix", "bgp_withdraw_prefix"}:
                if not str(step.get("prefix") or "").strip():
                    return {"valid": False, "error": f"{action} requires prefix"}
                if not str(step.get("protocol_id") or "").strip():
                    return {"valid": False, "error": f"{action} requires protocol_id"}
        return {"valid": True, "playbook": {"yaml_len": len(playbook_yaml)}}


class FakeSeedOpsAPIHijackSelectorValidation(FakeSeedOpsAPI):
    def playbook_validate(self, playbook_yaml: str):
        parsed = yaml.safe_load(playbook_yaml) or {}
        for step in parsed.get("steps", []) or []:
            if not isinstance(step, dict):
                continue
            action = step.get("action")
            if action in {"bgp_announce_prefix", "bgp_withdraw_prefix"}:
                selector = step.get("selector") or {}
                if selector.get("asn") != [151]:
                    return {"valid": False, "error": f"{action} selector.asn missing"}
                if not str(step.get("prefix") or "").strip():
                    return {"valid": False, "error": f"{action} requires prefix"}
        return {"valid": True, "playbook": {"yaml_len": len(playbook_yaml)}}


class FakeSeedOpsAPIFrrLiveValidation(FakeSeedOpsAPI):
    def playbook_validate(self, playbook_yaml: str):
        parsed = yaml.safe_load(playbook_yaml) or {}
        defaults = parsed.get("defaults") or {}
        if defaults.get("selector") != {"asn": [151], "role": ["BorderRouter"]}:
            return {"valid": False, "error": "defaults.selector must be fixed to A12 FRR live scope"}
        if "finally" in parsed or "vars" in parsed:
            return {"valid": False, "error": "legacy finally/vars must be removed"}

        steps = [step for step in parsed.get("steps") or [] if isinstance(step, dict)]
        for step in steps:
            if isinstance(step.get("params"), dict):
                return {"valid": False, "error": "params dict must be flattened"}

        announce = next((step for step in steps if step.get("action") == "bgp_announce_prefix"), None)
        withdraw = next((step for step in steps if step.get("action") == "bgp_withdraw_prefix"), None)
        if not announce or not withdraw:
            return {"valid": False, "error": "announce/withdraw steps required"}
        if announce.get("selector") != {"asn": [151], "role": ["BorderRouter"]}:
            return {"valid": False, "error": "announce selector must target A12 FRR router"}
        if withdraw.get("selector") != {"asn": [151], "role": ["BorderRouter"]}:
            return {"valid": False, "error": "withdraw selector must target A12 FRR router"}
        if announce.get("prefix") != "198.51.100.0/24" or withdraw.get("prefix") != "198.51.100.0/24":
            return {"valid": False, "error": "announce/withdraw prefix mismatch"}
        if announce.get("protocol_id") != "a12_frr_inject" or withdraw.get("protocol_id") != "a12_frr_inject":
            return {"valid": False, "error": "announce/withdraw protocol_id mismatch"}
        if withdraw.get("on_error") != "continue":
            return {"valid": False, "error": "withdraw must keep on_error=continue"}

        customer_summary = next((step for step in steps if step.get("id") == "verify_customer_summary"), None)
        if not customer_summary:
            return {"valid": False, "error": "missing customer summary step"}
        if customer_summary.get("action") != "routing_protocol_summary":
            return {"valid": False, "error": "customer summary must become routing_protocol_summary"}
        if customer_summary.get("selector") != {"asn": [151], "role": ["BorderRouter"]}:
            return {"valid": False, "error": "customer summary selector must target A12 FRR router"}

        verify_present = next((step for step in steps if step.get("id") == "verify_prefix_present"), None)
        if not verify_present:
            return {"valid": False, "error": "missing verify_prefix_present step"}
        if verify_present.get("selector") != {"asn": [151], "role": ["BorderRouter"]}:
            return {"valid": False, "error": "verify_prefix_present must target A12 FRR router"}

        route_checks = [step for step in steps if step.get("action") == "routing_looking_glass"]
        if len(route_checks) < 2:
            return {"valid": False, "error": "expected explicit FRR verification before/after mutation"}
        if not any(step.get("id") == "post_withdraw_frr_state" for step in route_checks):
            return {"valid": False, "error": "missing post-withdraw verification step"}
        return {"valid": True, "playbook": {"yaml_len": len(playbook_yaml)}}


class FakeSeedOpsAPIStrictLegacyNormalization(FakeSeedOpsAPI):
    def playbook_validate(self, playbook_yaml: str):
        parsed = yaml.safe_load(playbook_yaml) or {}
        defaults = parsed.get("defaults") or {}
        default_selector = defaults.get("selector") or {}
        if default_selector.get("role") != ["BorderRouter"]:
            return {"valid": False, "error": "defaults.selector.role missing"}

        steps = parsed.get("steps") or []
        by_action = {step.get("action"): step for step in steps if isinstance(step, dict)}
        ops_exec = by_action.get("ops_exec") or {}
        if not str(ops_exec.get("command") or "").strip():
            return {"valid": False, "error": "ops_exec requires command"}
        if (ops_exec.get("selector") or {}).get("role") != ["BorderRouter"]:
            return {"valid": False, "error": "ops_exec selector.role missing"}

        bgp_summary = by_action.get("routing_bgp_summary") or {}
        if (bgp_summary.get("selector") or {}).get("node_id") != "as150/router0":
            return {"valid": False, "error": "routing_bgp_summary selector.node_id missing"}

        ping = by_action.get("ping") or {}
        if (ping.get("selector") or {}).get("node_id") != "as150/host0":
            return {"valid": False, "error": "ping selector.node_id missing"}
        if ping.get("dst") != "10.151.0.71":
            return {"valid": False, "error": "ping dst missing"}

        faults = [step for step in steps if isinstance(step, dict) and step.get("action") == "inject_fault"]
        if len(faults) != 2:
            return {"valid": False, "error": "expected two inject_fault steps"}
        fault_step = next((step for step in faults if step.get("id") == "fault"), {})
        rollback_step = next((step for step in faults if step.get("id") == "rollback"), {})
        if fault_step.get("fault_type") != "packet_loss":
            return {"valid": False, "error": "inject_fault fault_type missing"}
        if fault_step.get("params") != "15":
            return {"valid": False, "error": "inject_fault params missing"}
        if (fault_step.get("selector") or {}).get("node_id") != "as150/router0":
            return {"valid": False, "error": "inject_fault selector.node_id missing"}
        if rollback_step.get("fault_type") != "reset":
            return {"valid": False, "error": "rollback fault_type missing"}

        return {"valid": True, "playbook": {"yaml_len": len(playbook_yaml)}}


class FakeSeedOpsAPIStrictScopeNormalization(FakeSeedOpsAPI):
    def playbook_validate(self, playbook_yaml: str):
        parsed = yaml.safe_load(playbook_yaml) or {}
        steps = parsed.get("steps") or []
        by_id = {step.get("id"): step for step in steps if isinstance(step, dict)}

        proto = by_id.get("proto") or {}
        if proto.get("selector") != {}:
            return {"valid": False, "error": "routing_protocol_summary selector must normalize to {}"}

        glass = by_id.get("glass") or {}
        if glass.get("selector") != {}:
            return {"valid": False, "error": "routing_looking_glass selector must normalize to {}"}
        if "target" in glass:
            return {"valid": False, "error": "routing_looking_glass target should be removed"}

        evidence = by_id.get("evidence") or {}
        if evidence.get("selector") != {}:
            return {"valid": False, "error": "capture_evidence selector must normalize to {}"}
        if evidence.get("evidence_type") != "full":
            return {"valid": False, "error": "capture_evidence evidence_type missing"}

        return {"valid": True, "playbook": {"yaml_len": len(playbook_yaml)}}


class FakeSeedOpsAPIFailThenSucceed(FakeSeedOpsAPI):
    def __init__(self):
        super().__init__(terminal_status="succeeded")
        self.run_count = 0

    def playbook_run(self, workspace_id: str, playbook_yaml: str):
        self.playbook_run_called = True
        self.run_count += 1
        return {"job_id": f"job{self.run_count}", "status": "queued", "workspace_id": workspace_id}

    def job_get(self, job_id: str):
        if job_id == "job1":
            return {"job": {"job_id": job_id, "status": "failed", "message": "step failed"}}
        return {"job": {"job_id": job_id, "status": "succeeded"}}


class FakeSeedOpsAPIPreAttached(FakeSeedOpsAPI):
    def __init__(self):
        super().__init__(terminal_status="succeeded")
        self.workspaces = [{"workspace_id": "ws-pre", "name": "lab1", "attach_type": "compose"}]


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


def _llm_plan_missing_required_args(**kwargs):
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
            "  - action: traceroute\n"
            "    id: trace\n"
            "  - action: sleep\n"
            "    id: pause\n"
            "  - action: capture_evidence\n"
            "    id: evidence\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_missing_fields"],
    )


def _llm_hijack_plan_missing_prefix(**kwargs):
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
            "  selector:\n"
            "    asn: [151]\n"
            "steps:\n"
            "  - action: workspace_refresh\n"
            "    id: refresh\n"
            "  - action: bgp_announce_prefix\n"
            "    id: hijack\n"
            "  - action: bgp_withdraw_prefix\n"
            "    id: rollback\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_hijack_missing_prefix"],
    )


def _llm_hijack_plan_missing_selector(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "version: 1\n"
            "name: llm_plan\n"
            "steps:\n"
            "  - action: workspace_refresh\n"
            "    id: refresh\n"
            "  - action: bgp_announce_prefix\n"
            "    id: hijack\n"
            "    prefix: 10.150.0.0/24\n"
            "  - action: bgp_withdraw_prefix\n"
            "    id: rollback\n"
            "    prefix: 10.150.0.0/24\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_hijack_missing_selector"],
    )


def _llm_hijack_plan_probe_ip_template(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "version: 1\n"
            "name: llm_plan\n"
            "steps:\n"
            "  - action: workspace_refresh\n"
            "    id: refresh\n"
            "  - action: traceroute\n"
            "    id: trace\n"
            "    target: \"{{ probe_ip }}\"\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_hijack_probe_ip_template"],
    )


def _llm_hijack_plan_host_probe_then_router_hijack(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "version: 1\n"
            "name: llm_plan\n"
            "steps:\n"
            "  - action: traceroute\n"
            "    id: host_trace\n"
            "    selector:\n"
            "      role: Host\n"
            "    dst: 10.150.0.1\n"
            "  - action: bgp_announce_prefix\n"
            "    id: hijack\n"
            "    selector:\n"
            "      role:\n"
            "        - BorderRouter\n"
            "        - Router\n"
            "      asn:\n"
            "        - 151\n"
            "    prefix: 10.150.0.0/24\n"
            "    protocol_id: seedops_hijack_10_150_0_0_24\n"
            "    table: t_direct\n"
            "  - action: bgp_withdraw_prefix\n"
            "    id: rollback\n"
            "    selector:\n"
            "      role:\n"
            "        - BorderRouter\n"
            "        - Router\n"
            "      asn:\n"
            "        - 151\n"
            "    prefix: 10.150.0.0/24\n"
            "    protocol_id: seedops_hijack_10_150_0_0_24\n"
            "    table: t_direct\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_hijack_host_probe_then_router_hijack"],
    )


def _llm_plan_missing_save_as(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "version: 1\n"
            "name: llm_plan\n"
            "steps:\n"
            "  - action: workspace_refresh\n"
            "    id: refresh\n"
            "  - action: routing_bgp_summary\n"
            "    id: bgp_before\n"
            "  - action: traceroute\n"
            "    id: trace_before\n"
            "    dst: 10.150.0.1\n"
            "  - action: bgp_announce_prefix\n"
            "    id: hijack\n"
            "    selector:\n"
            "      asn:\n"
            "        - 151\n"
            "    prefix: 10.150.0.0/24\n"
            "    protocol_id: seedops_hijack_10_150_0_0_24\n"
            "    table: t_direct\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_plan_missing_save_as"],
    )


def _llm_plan_with_finally_block(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "playbook_version: 1\n"
            "name: llm_plan\n"
            "steps:\n"
            "  - action: workspace_refresh\n"
            "    id: refresh\n"
            "  - action: bgp_announce_prefix\n"
            "    id: hijack\n"
            "    selector:\n"
            "      asn:\n"
            "        - 151\n"
            "    prefix: 198.51.100.0/24\n"
            "finally:\n"
            "  - action: bgp_withdraw_prefix\n"
            "    id: rollback\n"
            "    selector:\n"
            "      asn:\n"
            "        - 151\n"
            "    prefix: 198.51.100.0/24\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_plan_with_finally_block"],
    )


def _llm_plan_with_vars_and_invalid_example_asn(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "playbook_version: 1\n"
            "name: llm_plan\n"
            "vars:\n"
            "  origin_selector:\n"
            "    asn: 12\n"
            "    role: BorderRouter\n"
            "    implementation: frr\n"
            "steps:\n"
            "  - action: routing_protocol_summary\n"
            "    id: proto\n"
            "    selector: '{{ origin_selector }}'\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_plan_with_vars_and_invalid_example_asn"],
    )


def _llm_capture_evidence_invalid_type(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "version: 1\n"
            "name: llm_plan\n"
            "steps:\n"
            "  - action: capture_evidence\n"
            "    id: evidence\n"
            "    selector:\n"
            "      role: Host\n"
            "    evidence_type: dashboard_state\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_capture_evidence_invalid_type"],
    )


def _llm_a12_frr_live_drill_messy(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "playbook_version: 1\n"
            "name: llm_plan\n"
            "vars:\n"
            "  live_selector:\n"
            "    asn: 12\n"
            "    role: BorderRouter\n"
            "steps:\n"
            "  - action: routing_bgp_summary\n"
            "    id: verify_customer_summary\n"
            "    selector: '{{ live_selector }}'\n"
            "  - action: bgp_announce_prefix\n"
            "    id: announce\n"
            "    params:\n"
            "      selector: '{{ live_selector }}'\n"
            "      prefix: 198.51.100.0/24\n"
            "      protocol_id: a12_frr_inject\n"
            "      table: t_direct\n"
            "  - action: ops_exec\n"
            "    id: verify_prefix_present\n"
            "    command: vtysh -c 'show ip bgp 198.51.100.0/24'\n"
            "finally:\n"
            "  - action: bgp_withdraw_prefix\n"
            "    id: rollback\n"
            "    params:\n"
            "      selector: '{{ live_selector }}'\n"
            "      prefix: 198.51.100.0/24\n"
            "      protocol_id: a12_frr_inject\n"
            "      table: t_direct\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_a12_frr_live_drill_messy"],
    )


def _llm_legacy_alias_plan(**kwargs):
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
            "  selector:\n"
            "    roles:\n"
            "      - BorderRouter\n"
            "steps:\n"
            "  - action: workspace_refresh\n"
            "    id: refresh\n"
            "  - action: ops_exec\n"
            "    id: bird\n"
            "    selector:\n"
            "      roles:\n"
            "        - BorderRouter\n"
            "    commands:\n"
            "      - birdc show protocols\n"
            "      - birdc show route export all\n"
            "  - action: routing_bgp_summary\n"
            "    id: bgp\n"
            "    params:\n"
            "      node: as150/router0\n"
            "  - action: ping\n"
            "    id: ping_from_host\n"
            "    params:\n"
            "      source: as150/host0\n"
            "      target: 10.151.0.71\n"
            "      count: 2\n"
            "  - action: inject_fault\n"
            "    id: fault\n"
            "    params:\n"
            "      node: as150/router0\n"
            "      fault: packet_loss\n"
            "      percent: 15\n"
            "      interface: eth1\n"
            "      duration_seconds: 20\n"
            "  - action: inject_fault\n"
            "    id: rollback\n"
            "    params:\n"
            "      node: as150/router0\n"
            "      fault: reset\n"
            "      interface: eth1\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_legacy_aliases"],
    )


def _llm_nested_params_plan(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "version: 1\n"
            "name: llm_plan\n"
            "steps:\n"
            "  - action: routing_bgp_summary\n"
            "    id: bgp_scope\n"
            "    params:\n"
            "      selector:\n"
            "        asns:\n"
            "          - 151\n"
            "  - action: ops_logs\n"
            "    id: logs\n"
            "    params:\n"
            "      node_id: as151/host0\n"
            "      lines: 50\n"
            "  - action: ping\n"
            "    id: ping\n"
            "    params:\n"
            "      source: as151/host0\n"
            "      dst: 10.151.0.71\n"
            "  - action: pcap_capture\n"
            "    id: pcap\n"
            "    params:\n"
            "      node_id: as151/host0\n"
            "      duration_seconds: 20\n"
            "      filter: tcp port 25\n"
            "  - action: sleep\n"
            "    id: wait\n"
            "    params:\n"
            "      seconds: 22\n"
            "  - action: capture_evidence\n"
            "    id: evidence\n"
            "    params:\n"
            "      evidence_type: logs\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_nested_params"],
    )


def _llm_scope_alias_plan(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "version: 1\n"
            "name: llm_scope_aliases\n"
            "steps:\n"
            "  - action: workspace_refresh\n"
            "    id: refresh\n"
            "  - action: routing_protocol_summary\n"
            "    id: proto\n"
            "    with:\n"
            "      selector: all\n"
            "  - action: routing_looking_glass\n"
            "    id: glass\n"
            "    target:\n"
            "      scope: all_nodes\n"
            "  - action: capture_evidence\n"
            "    id: evidence\n"
            "    include:\n"
            "      - proto\n"
            "      - glass\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_scope_aliases"],
    )


def _llm_selector_all_map_plan(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "version: 1\n"
            "name: llm_selector_all_map\n"
            "steps:\n"
            "  - action: workspace_refresh\n"
            "    id: refresh\n"
            "  - action: routing_protocol_summary\n"
            "    id: proto\n"
            "    selector:\n"
            "      all: true\n"
            "  - action: capture_evidence\n"
            "    id: evidence\n"
            "    include:\n"
            "      - proto\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_selector_all_map"],
    )


def _llm_selector_protocol_key_plan(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "version: 1\n"
            "name: llm_selector_protocol_key\n"
            "steps:\n"
            "  - action: workspace_refresh\n"
            "    id: refresh\n"
            "  - action: routing_protocol_summary\n"
            "    id: proto\n"
            "    selector:\n"
            "      protocols:\n"
            "        - bgp\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_selector_protocol_key"],
    )


def _llm_missing_safe_selector_plan(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "version: 1\n"
            "name: llm_missing_safe_selector\n"
            "steps:\n"
            "  - action: routing_protocol_summary\n"
            "    id: proto\n"
            "    protocols:\n"
            "      - bgp\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_missing_safe_selector"],
    )


def _llm_ping_without_selector_plan(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "version: 1\n"
            "name: llm_ping_without_selector\n"
            "steps:\n"
            "  - action: ping\n"
            "    id: ping_probe\n"
            "    dst: 10.150.0.71\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_ping_without_selector"],
    )


def _llm_pcap_without_selector_plan(**kwargs):
    output_dir = kwargs.get("attach_output_dir") or "/tmp/output"
    return LlmPlannerOutput(
        workspace=WorkspacePlan(
            name=str(kwargs.get("workspace_name") or "lab1"),
            attach=WorkspaceAttachHint(type="compose", output_dir=str(output_dir)),
        ),
        playbook_yaml=(
            "version: 1\n"
            "name: llm_pcap_without_selector\n"
            "steps:\n"
            "  - action: pcap_capture\n"
            "    id: pcap_probe\n"
            "    duration_seconds: 5\n"
            "    filter: tcp port 25\n"
        ),
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=["llm_pcap_without_selector"],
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
    assert result["summary"]["scale_hint"] == "small"
    assert result["summary"]["verification_status"] == "verified"
    assert result["summary"]["environment_snapshot"]["inventory_summary"]["total_nodes"] == 2
    assert result["summary"]["visibility_mode"] == "runtime_full"
    assert result["summary"]["attach_type"] == "compose"
    assert result["summary"]["redacted_fields"] == ["container_name", "node_id", "labels"]
    assert result["summary"]["tool_usage_summary"]["routing"]["count"] == 1
    assert result["summary"]["ops_exec_count"] == 0
    assert result["summary"]["high_level_action_count"] == 2
    assert result["summary"]["unresolved_issues"] == []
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


def test_seedagent_compile_playbook_normalizes_missing_llm_step_args():
    service = SeedAgentService(api_factory=FakeSeedOpsAPI, llm_planner=_llm_plan_missing_required_args)
    result = service.compile_playbook(
        request="trace and collect evidence",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="read_only",
        invoked_tool="seed_agent_plan",
    )
    assert result["status"] == "ok"
    assert result["planner_mode"] == "llm_primary"
    assert any("missing dst" in warning.lower() for warning in result["warnings"])
    assert any("missing evidence_type" in warning.lower() for warning in result["warnings"])
    assert any("sleep missing seconds" in warning.lower() for warning in result["warnings"])

    parsed = yaml.safe_load(result["playbook_yaml"])
    steps = parsed["steps"]
    trace_step = next(step for step in steps if step.get("action") == "traceroute")
    sleep_step = next(step for step in steps if step.get("action") == "sleep")
    evidence_step = next(step for step in steps if step.get("action") == "capture_evidence")
    assert trace_step["dst"] == "1.1.1.1"
    assert trace_step["selector"] == {}
    assert sleep_step["seconds"] == 1
    assert evidence_step["evidence_type"] == "full"


def test_seedagent_compile_playbook_uses_redacted_runtime_context_for_pre_attached_workspace():
    captured: dict[str, object] = {}

    def _capturing_llm(**kwargs):
        captured["runtime_context"] = kwargs.get("runtime_context")
        return _llm_safe_plan(**kwargs)

    service = SeedAgentService(api_factory=FakeSeedOpsAPIPreAttached, llm_planner=_capturing_llm)
    result = service.compile_playbook(
        request="summarize the running environment and propose read-only diagnostics",
        workspace_name="lab1",
        policy_profile="read_only",
        invoked_tool="seed_agent_plan",
    )

    assert result["status"] == "ok"
    runtime_context = captured["runtime_context"]
    assert runtime_context == {
        "workspace_id": "ws-pre",
        "inventory_summary": {
            "total_nodes": 2,
            "asn_count": 1,
            "asns": [100],
            "role_counts": {"BorderRouter": 1, "Host": 1},
            "class_counts": {"Routing": 1, "WebService": 1},
            "scale_hint": "small",
        },
    }
    text = yaml.safe_dump(runtime_context, sort_keys=True)
    assert "/tmp/output" not in text
    assert "sample_node_ids" not in text
    assert "attach" not in text


def test_seedagent_compile_playbook_normalizes_legacy_llm_schema_aliases():
    service = SeedAgentService(api_factory=FakeSeedOpsAPI, llm_planner=_llm_legacy_alias_plan)
    result = service.compile_playbook(
        request="Attach to a live runtime, inspect BGP state, run bounded diagnostics, inject packet loss, and roll back.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="net_ops",
        invoked_tool="seed_agent_plan",
    )

    assert result["status"] == "ok"
    assert result["planner_mode"] == "llm_primary"
    parsed = yaml.safe_load(result["playbook_yaml"])
    assert parsed["defaults"]["selector"]["role"] == ["BorderRouter"]

    steps = parsed["steps"]
    ops_exec_step = next(step for step in steps if step.get("action") == "ops_exec")
    bgp_step = next(step for step in steps if step.get("action") == "routing_bgp_summary")
    ping_step = next(step for step in steps if step.get("action") == "ping")
    fault_step = next(step for step in steps if step.get("id") == "fault")
    rollback_step = next(step for step in steps if step.get("id") == "rollback")

    assert ops_exec_step["selector"]["role"] == ["BorderRouter"]
    assert ops_exec_step["command"] == "birdc show protocols ; birdc show route export all"
    assert bgp_step["selector"]["node_id"] == "as150/router0"
    assert ping_step["selector"]["node_id"] == "as150/host0"
    assert ping_step["dst"] == "10.151.0.71"
    assert ping_step["count"] == 2
    assert fault_step["selector"]["node_id"] == "as150/router0"
    assert fault_step["fault_type"] == "packet_loss"
    assert fault_step["params"] == "15"
    assert fault_step["interface"] == "eth1"
    assert fault_step["timeout_seconds"] == 20
    assert rollback_step["fault_type"] == "reset"
    assert rollback_step["interface"] == "eth1"

    warning_text = "\n".join(result["warnings"]).lower()
    assert "normalized to 'role'" in warning_text
    assert "promoted legacy command field" in warning_text or "merged legacy commands" in warning_text
    assert "promoted legacy fault field" in warning_text


def test_seedagent_run_ops_keeps_llm_primary_after_legacy_schema_normalization():
    api = FakeSeedOpsAPIStrictLegacyNormalization(terminal_status="succeeded")
    service = SeedAgentService(api_factory=lambda: api, llm_planner=_llm_legacy_alias_plan)

    result = service.run_ops(
        request="Attach to the live runtime, inspect BGP state, inject bounded packet loss on as150/router0, and roll back after verification.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="net_ops",
        follow_job=True,
        download_artifacts=False,
        invoked_tool="seed_agent_run",
    )

    assert result["status"] == "ok"
    assert result["compiled_plan"]["planner_mode"] == "llm_primary"
    assert result["compiled_plan"]["fallback_used"] is False
    assert result["summary"]["job_status"] == "succeeded"
    assert result["summary"]["rollback_status"] == "verified"
    assert not any("switched to template fallback" in warning.lower() for warning in result["warnings"])


def test_seedagent_compile_playbook_promotes_nested_params_fields():
    service = SeedAgentService(api_factory=FakeSeedOpsAPI, llm_planner=_llm_nested_params_plan)
    result = service.compile_playbook(
        request="Inspect scoped BGP state, gather logs, capture pcap, wait, and collect evidence.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="net_ops",
        invoked_tool="seed_agent_plan",
    )

    assert result["status"] == "ok"
    assert result["planner_mode"] == "llm_primary"
    parsed = yaml.safe_load(result["playbook_yaml"])
    steps = {step["id"]: step for step in parsed["steps"]}

    assert steps["bgp_scope"]["selector"]["asn"] == [151]
    assert steps["logs"]["selector"]["node_id"] == "as151/host0"
    assert steps["logs"]["tail"] == 50
    assert steps["ping"]["selector"]["node_id"] == "as151/host0"
    assert steps["ping"]["dst"] == "10.151.0.71"
    assert steps["pcap"]["selector"]["node_id"] == "as151/host0"
    assert steps["pcap"]["duration_seconds"] == 20
    assert steps["pcap"]["filter"] == "tcp port 25"
    assert steps["wait"]["seconds"] == 22
    assert steps["evidence"]["evidence_type"] == "logs"


def test_seedagent_run_ops_normalizes_scope_aliases_without_fallback():
    api = FakeSeedOpsAPIStrictScopeNormalization(terminal_status="succeeded")
    service = SeedAgentService(api_factory=lambda: api, llm_planner=_llm_scope_alias_plan)

    result = service.run_ops(
        request="Attach to the running output, refresh inventory, summarize BGP neighbors, and collect concise evidence.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="read_only",
        follow_job=True,
        download_artifacts=False,
        invoked_tool="seed_agent_run",
    )

    assert result["status"] == "ok"
    assert result["compiled_plan"]["planner_mode"] == "llm_primary"
    assert result["compiled_plan"]["fallback_used"] is False
    assert result["summary"]["job_status"] == "succeeded"
    warning_text = "\n".join(result["warnings"]).lower()
    assert "with.selector" in warning_text or "selector='all'" in warning_text
    assert "target.scope" in warning_text
    assert "capture_evidence missing selector" in warning_text


def test_seedagent_compile_playbook_normalizes_selector_all_mapping():
    service = SeedAgentService(api_factory=FakeSeedOpsAPI, llm_planner=_llm_selector_all_map_plan)
    result = service.compile_playbook(
        request="Attach to the running output and collect concise routing evidence.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="read_only",
        invoked_tool="seed_agent_plan",
    )

    assert result["status"] == "ok"
    assert result["planner_mode"] == "llm_primary"
    parsed = yaml.safe_load(result["playbook_yaml"])
    steps = {step["id"]: step for step in parsed["steps"]}
    assert steps["proto"]["selector"] == {}
    assert steps["evidence"]["selector"] == {}
    warning_text = "\n".join(result["warnings"]).lower()
    assert "selector.all=true" in warning_text


def test_seedagent_compile_playbook_drops_unsupported_selector_keys():
    service = SeedAgentService(api_factory=FakeSeedOpsAPI, llm_planner=_llm_selector_protocol_key_plan)
    result = service.compile_playbook(
        request="Attach to the running output and summarize protocol state.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="read_only",
        invoked_tool="seed_agent_plan",
    )

    assert result["status"] == "ok"
    assert result["planner_mode"] == "llm_primary"
    parsed = yaml.safe_load(result["playbook_yaml"])
    steps = {step["id"]: step for step in parsed["steps"]}
    assert steps["proto"]["selector"] == {}
    warning_text = "\n".join(result["warnings"]).lower()
    assert "dropped unsupported selector key 'protocols'" in warning_text


def test_seedagent_compile_playbook_defaults_selector_for_safe_read_only_actions():
    service = SeedAgentService(api_factory=FakeSeedOpsAPI, llm_planner=_llm_missing_safe_selector_plan)
    result = service.compile_playbook(
        request="Attach to the running output and summarize routing protocols.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="read_only",
        invoked_tool="seed_agent_plan",
    )

    assert result["status"] == "ok"
    assert result["planner_mode"] == "llm_primary"
    parsed = yaml.safe_load(result["playbook_yaml"])
    steps = {step["id"]: step for step in parsed["steps"]}
    assert steps["proto"]["selector"] == {}
    warning_text = "\n".join(result["warnings"]).lower()
    assert "routing_protocol_summary missing selector" in warning_text


def test_seedagent_compile_playbook_defaults_selector_for_ping_without_source():
    service = SeedAgentService(api_factory=FakeSeedOpsAPI, llm_planner=_llm_ping_without_selector_plan)
    result = service.compile_playbook(
        request="Attach to the running output and check simple reachability.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="read_only",
        invoked_tool="seed_agent_plan",
    )

    assert result["status"] == "ok"
    assert result["planner_mode"] == "llm_primary"
    parsed = yaml.safe_load(result["playbook_yaml"])
    steps = {step["id"]: step for step in parsed["steps"]}
    assert steps["ping_probe"]["selector"] == {}
    warning_text = "\n".join(result["warnings"]).lower()
    assert "ping missing selector" in warning_text


def test_seedagent_compile_playbook_defaults_selector_for_pcap_capture():
    service = SeedAgentService(api_factory=FakeSeedOpsAPI, llm_planner=_llm_pcap_without_selector_plan)
    result = service.compile_playbook(
        request="Attach to the running output and do passive packet capture.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="read_only",
        invoked_tool="seed_agent_plan",
    )

    assert result["status"] == "ok"
    assert result["planner_mode"] == "llm_primary"
    parsed = yaml.safe_load(result["playbook_yaml"])
    steps = {step["id"]: step for step in parsed["steps"]}
    assert steps["pcap_probe"]["selector"] == {}
    warning_text = "\n".join(result["warnings"]).lower()
    assert "pcap_capture missing selector" in warning_text


def test_seedagent_ops_retries_once_when_job_interrupted_by_restart():
    api = FakeSeedOpsAPIRestartThenRecover()
    service = SeedAgentService(api_factory=lambda: api, llm_planner=_llm_safe_plan)

    result = service.run_ops(
        request="attach and summarize bgp",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="read_only",
        follow_job=True,
        download_artifacts=False,
        invoked_tool="seed_agent_run",
    )

    assert result["status"] == "ok"
    assert result["summary"]["job_status"] == "succeeded"
    assert result["summary"]["retry_count"] == 1
    assert api.run_count == 2
    assert any("retrying once" in warning.lower() for warning in result["warnings"])


def test_seedagent_run_ops_normalizes_hijack_prefix_for_strict_validation():
    api = FakeSeedOpsAPIStrictPrefixValidation(terminal_status="succeeded")
    service = SeedAgentService(api_factory=lambda: api, llm_planner=_llm_hijack_plan_missing_prefix)

    result = service.run_ops(
        request="Perform live prefix hijack from as151 for 10.150.0.0/24 and rollback.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="net_ops",
        follow_job=True,
        download_artifacts=False,
        invoked_tool="seed_agent_run",
    )

    assert result["status"] == "ok"
    assert result["compiled_plan"]["planner_mode"] == "llm_primary"
    assert any("missing prefix" in warning.lower() for warning in result["warnings"])
    assert any("missing protocol_id" in warning.lower() for warning in result["warnings"])
    assert result["summary"]["risky_action_count"] == 2
    assert result["summary"]["rollback_status"] == "verified"


def test_seedagent_run_ops_defaults_hijack_selector_from_request_attacker_asn():
    api = FakeSeedOpsAPIHijackSelectorValidation(terminal_status="succeeded")
    service = SeedAgentService(api_factory=lambda: api, llm_planner=_llm_hijack_plan_missing_selector)

    result = service.run_ops(
        request="Perform live prefix hijack from as151 for 10.150.0.0/24 and rollback.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="net_ops",
        follow_job=True,
        download_artifacts=False,
        invoked_tool="seed_agent_run",
    )

    assert result["status"] == "ok"
    assert result["compiled_plan"]["planner_mode"] == "llm_primary"
    assert any("missing selector" in warning.lower() for warning in result["warnings"])
    assert result["summary"]["selected_scope"] == {"asn": [151]}
    assert result["summary"]["rollback_status"] == "verified"


def test_seedagent_compile_playbook_normalizes_probe_ip_template_from_request_prefix():
    service = SeedAgentService(api_factory=FakeSeedOpsAPI, llm_planner=_llm_hijack_plan_probe_ip_template)

    result = service.compile_playbook(
        request="Perform live prefix hijack from as151 for 10.150.0.0/24 and rollback.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="net_ops",
        invoked_tool="seed_agent_plan",
    )

    assert result["status"] == "ok"
    assert result["planner_mode"] == "llm_primary"
    parsed = yaml.safe_load(result["playbook_yaml"])
    steps = {step["id"]: step for step in parsed["steps"]}
    assert steps["trace"]["dst"] == "10.150.0.1"
    warning_text = "\n".join(result["warnings"]).lower()
    assert "probe_ip template" in warning_text


def test_seedagent_run_ops_prefers_risky_selector_in_summary_scope():
    api = FakeSeedOpsAPIHijackSelectorValidation(terminal_status="succeeded")
    service = SeedAgentService(api_factory=lambda: api, llm_planner=_llm_hijack_plan_host_probe_then_router_hijack)

    result = service.run_ops(
        request="Perform live prefix hijack from as151 for 10.150.0.0/24 and rollback.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="net_ops",
        follow_job=True,
        download_artifacts=False,
        invoked_tool="seed_agent_run",
    )

    assert result["status"] == "ok"
    assert result["summary"]["selected_scope"] == {"role": ["BorderRouter", "Router"], "asn": [151]}


def test_seedagent_compile_playbook_defaults_save_as_for_evidence_steps():
    service = SeedAgentService(api_factory=FakeSeedOpsAPI, llm_planner=_llm_plan_missing_save_as)

    result = service.compile_playbook(
        request="Perform live prefix hijack from as151 for 10.150.0.0/24 and rollback.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="net_ops",
        invoked_tool="seed_agent_plan",
    )

    assert result["status"] == "ok"
    parsed = yaml.safe_load(result["playbook_yaml"])
    steps = {step["id"]: step for step in parsed["steps"]}
    assert steps["refresh"]["save_as"] == "refresh"
    assert steps["bgp_before"]["save_as"] == "bgp_before"
    assert steps["trace_before"]["save_as"] == "trace_before"
    assert steps["hijack"]["save_as"] == "hijack"
    warning_text = "\n".join(result["warnings"]).lower()
    assert "missing save_as" in warning_text


def test_seedagent_compile_playbook_normalizes_finally_block_and_version_alias():
    service = SeedAgentService(api_factory=FakeSeedOpsAPI, llm_planner=_llm_plan_with_finally_block)

    result = service.compile_playbook(
        request="Run a FRR route injection drill with rollback.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="net_ops",
        invoked_tool="seed_agent_plan",
    )

    assert result["status"] == "ok"
    parsed = yaml.safe_load(result["playbook_yaml"])
    assert parsed["version"] == 1
    assert "finally" not in parsed
    steps = {step["id"]: step for step in parsed["steps"]}
    assert steps["rollback"]["on_error"] == "continue"
    warning_text = "\n".join(result["warnings"]).lower()
    assert "finally block" in warning_text


def test_seedagent_compile_playbook_inlines_vars_and_drops_invalid_runtime_asn():
    service = SeedAgentService(api_factory=FakeSeedOpsAPI, llm_planner=_llm_plan_with_vars_and_invalid_example_asn)

    result = service.compile_playbook(
        request="Attach to A12 output and audit FRR speakers without inferring ASNs from the example id.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="read_only",
        invoked_tool="seed_agent_plan",
    )

    assert result["status"] == "ok"
    parsed = yaml.safe_load(result["playbook_yaml"])
    assert "vars" not in parsed
    steps = {step["id"]: step for step in parsed["steps"]}
    assert steps["proto"]["selector"] == {"role": "BorderRouter"}
    warning_text = "\n".join(result["warnings"]).lower()
    assert "inlined vars references" in warning_text
    assert "example ids" in warning_text


def test_seedagent_run_ops_normalizes_a12_frr_live_drill_without_fallback():
    api = FakeSeedOpsAPIFrrLiveValidation(terminal_status="succeeded")
    service = SeedAgentService(api_factory=lambda: api, llm_planner=_llm_a12_frr_live_drill_messy)

    result = service.run_ops(
        request=(
            "Attach to A12 output; execute a controlled FRR route injection drill, "
            "announce prefix 198.51.100.0/24 from the FRR speaker, always roll it back, "
            "and verify the route is withdrawn cleanly."
        ),
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="net_ops",
        follow_job=True,
        download_artifacts=False,
        invoked_tool="seed_agent_run",
    )

    assert result["status"] == "ok"
    assert result["compiled_plan"]["planner_mode"] == "llm_primary"
    assert result["compiled_plan"]["fallback_used"] is False
    assert result["summary"]["selected_scope"] == {"asn": [151], "role": ["BorderRouter"]}
    parsed = yaml.safe_load(result["compiled_plan"]["playbook_yaml"])
    assert "finally" not in parsed
    assert "vars" not in parsed
    steps = [step for step in parsed["steps"] if isinstance(step, dict)]
    actions = [step["action"] for step in steps]
    assert "bgp_announce_prefix" in actions
    assert "bgp_withdraw_prefix" in actions
    customer_summary = next(step for step in steps if step.get("id") == "verify_customer_summary")
    assert customer_summary["action"] == "routing_protocol_summary"
    assert customer_summary["selector"] == {"asn": [151], "role": ["BorderRouter"]}
    verify_present = next(step for step in steps if step.get("id") == "verify_prefix_present")
    assert verify_present["selector"] == {"asn": [151], "role": ["BorderRouter"]}
    assert any(step.get("id") == "post_withdraw_frr_state" for step in steps)


def test_seedagent_compile_playbook_normalizes_invalid_capture_evidence_type():
    service = SeedAgentService(api_factory=FakeSeedOpsAPI, llm_planner=_llm_capture_evidence_invalid_type)

    result = service.compile_playbook(
        request="Compare route-state and event-view evidence in a read-only control-plane task.",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="read_only",
        invoked_tool="seed_agent_plan",
    )

    assert result["status"] == "ok"
    parsed = yaml.safe_load(result["playbook_yaml"])
    steps = {step["id"]: step for step in parsed["steps"]}
    assert steps["evidence"]["evidence_type"] == "full"
    warning_text = "\n".join(result["warnings"]).lower()
    assert "unsupported evidence_type" in warning_text


def test_seedagent_run_ops_runtime_failure_triggers_fallback_retry():
    api = FakeSeedOpsAPIFailThenSucceed()
    service = SeedAgentService(api_factory=lambda: api, llm_planner=_llm_safe_plan)

    result = service.run_ops(
        request="attach and summarize bgp",
        workspace_name="lab1",
        attach_output_dir="/tmp/output",
        policy_profile="read_only",
        follow_job=True,
        download_artifacts=False,
        invoked_tool="seed_agent_run",
    )

    assert result["status"] == "ok"
    assert result["compiled_plan"]["planner_mode"] == "template_fallback"
    assert result["compiled_plan"]["fallback_used"] is True
    assert api.run_count == 2
    assert any("runtime failed" in warning.lower() for warning in result["warnings"])
