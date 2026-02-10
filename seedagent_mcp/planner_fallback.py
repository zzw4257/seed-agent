from __future__ import annotations

import os
from typing import Any

import yaml

from .models import CompiledPlanResponse, WorkspaceAttachHint, WorkspacePlan


_ATTACH_HINTS = (
    "attach",
    "take over",
    "takeover",
    "adopt",
    "接管",
    "运行中",
    "already running",
)


def _request_has_any(request: str, candidates: tuple[str, ...]) -> bool:
    req = request.lower()
    return any(keyword in req for keyword in candidates)


def _build_workspace_plan(
    *,
    workspace_name: str,
    attach_output_dir: str | None,
    attach_name_regex: str | None,
) -> WorkspacePlan:
    attach = None
    if attach_output_dir:
        attach = WorkspaceAttachHint(type="compose", output_dir=os.path.abspath(str(attach_output_dir)))
    elif attach_name_regex:
        attach = WorkspaceAttachHint(type="labels", name_regex=str(attach_name_regex))
    return WorkspacePlan(name=workspace_name or "lab1", attach=attach)


def _build_playbook(request: str) -> tuple[str, list[str]]:
    req = request.lower()
    notes: list[str] = []

    defaults: dict[str, Any] = {
        "selector": {},
        "timeout_seconds": 20,
        "parallelism": 20,
        "max_output_chars": 8000,
    }

    if "router" in req or "bgp" in req:
        defaults["selector"] = {"role": ["BorderRouter", "Router"]}

    steps: list[dict[str, Any]] = [
        {
            "action": "workspace_refresh",
            "id": "refresh",
            "save_as": "refresh",
        }
    ]

    if "pcap" in req or "抓包" in req:
        steps.append(
            {
                "action": "pcap_capture",
                "id": "pcap",
                "duration_seconds": 10,
                "interface": "any",
                "save_as": "pcap_capture",
            }
        )
        notes.append("Fallback selected pcap capture workflow.")
    elif "evidence" in req or "forensic" in req or "取证" in req:
        steps.append(
            {
                "action": "capture_evidence",
                "id": "evidence",
                "evidence_type": "full",
                "save_as": "evidence",
            }
        )
        notes.append("Fallback selected evidence capture workflow.")
    elif "log" in req or "日志" in req:
        steps.append(
            {
                "action": "ops_logs",
                "id": "logs",
                "tail": 200,
                "save_as": "logs",
            }
        )
        notes.append("Fallback selected logs workflow.")
    elif "inventory" in req or "list nodes" in req or "节点" in req:
        steps.append(
            {
                "action": "inventory_list_nodes",
                "id": "nodes",
                "save_as": "inventory",
            }
        )
        notes.append("Fallback selected inventory workflow.")
    else:
        steps.append(
            {
                "action": "routing_bgp_summary",
                "id": "bgp",
                "save_as": "bgp_summary",
            }
        )
        notes.append("Fallback selected BGP summary workflow.")

    if "ping" in req:
        steps.append(
            {
                "action": "ping",
                "id": "ping",
                "dst": "1.1.1.1",
                "count": 2,
                "save_as": "ping",
            }
        )
        notes.append("Fallback added ping diagnostic step.")

    if "traceroute" in req or "trace" in req:
        steps.append(
            {
                "action": "traceroute",
                "id": "trace",
                "dst": "1.1.1.1",
                "save_as": "trace",
            }
        )
        notes.append("Fallback added traceroute diagnostic step.")

    playbook = {
        "version": 1,
        "name": "seedagent_fallback",
        "defaults": defaults,
        "steps": steps,
    }
    yaml_text = yaml.safe_dump(playbook, sort_keys=False, allow_unicode=True)
    return yaml_text, notes


def compile_fallback_plan(
    *,
    request_id: str,
    request: str,
    workspace_name: str,
    attach_output_dir: str | None,
    attach_name_regex: str | None,
    policy_profile: str,
    fallback_reason: str | None = None,
) -> CompiledPlanResponse:
    """Compile a deterministic plan without relying on the LLM."""

    workspace = _build_workspace_plan(
        workspace_name=workspace_name,
        attach_output_dir=attach_output_dir,
        attach_name_regex=attach_name_regex,
    )
    playbook_yaml, notes = _build_playbook(request)
    warnings: list[str] = []

    if fallback_reason:
        notes.append(f"Fallback reason: {fallback_reason}")

    status = "ok"
    if _request_has_any(request, _ATTACH_HINTS) and workspace.attach is None:
        status = "needs_input"
        warnings.append("Attach intent detected but no attach_output_dir or attach_name_regex was provided.")
        notes.append("Provide attach_output_dir or attach_name_regex to execute against a running network.")

    return CompiledPlanResponse(
        request_id=request_id,
        status=status,
        warnings=warnings,
        errors=[],
        planner_mode="template_fallback",
        playbook_yaml=playbook_yaml,
        workspace=workspace,
        policy={"policy_profile": policy_profile},
        fallback_used=True,
        follow_job=True,
        download_artifacts=False,
        artifacts_dir="./seedops_artifacts",
        notes=notes,
    )
