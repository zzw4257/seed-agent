"""Planner node for SeedOps (generate playbooks + attach plan)."""

from __future__ import annotations

import json
from typing import Any, Dict

from agent.seedops.models import SeedOpsPlan


SEEDOPS_PLANNER_PROMPT = """You are a SeedOps operations planner.

Your job: produce a JSON plan for operating an already-running SEED network via SeedOps MCP tools.

Constraints:
- You MUST output ONLY valid JSON (no markdown).
- The plan must follow this schema:
{
  "workspace": {
    "name": "lab1",
    "attach": {
      "type": "compose|labels",
      "output_dir": "/path/to/output",        # when type=compose
      "name_regex": "regex",                 # when type=labels
      "label_prefix": "org.seedsecuritylabs.seedemu.meta."
    } | null
  },
  "playbook_yaml": "<YAML string, v1>",
  "follow_job": true,
  "download_artifacts": false,
  "artifacts_dir": "./seedops_artifacts",
  "notes": "optional"
}

Playbook YAML (v1) supported actions:
- workspace_refresh
- inventory_list_nodes
- ops_exec
- ops_logs
- routing_bgp_summary
- ping
- traceroute
- inject_fault
- capture_evidence
- pcap_capture
- sleep

Guidelines:
- Prefer playbooks for multi-step ops. Use defaults.selector and explicit {} to select all.
- Include save_as for important results and for pcap_capture (artifacts will be created).
- If the user asks for pcap, include a pcap_capture step.
- If critical inputs are missing (e.g. output_dir), set workspace.attach=null and mention it in notes.
"""


def seedops_planner_node(state: dict) -> Dict[str, Any]:
    from llm.provider import get_completion

    # Provide some context about the existing ops session (if any)
    seedops_ctx = state.get("seedops") or {}
    ctx_text = json.dumps(seedops_ctx, ensure_ascii=False)

    user_request = state["user_request"]
    messages = [
        {"role": "system", "content": SEEDOPS_PLANNER_PROMPT},
        {"role": "user", "content": f"SeedOps session context: {ctx_text}\n\nRequest: {user_request}"},
    ]

    try:
        content = get_completion(messages)
        plan_raw = json.loads(content.strip())
        plan = SeedOpsPlan.model_validate(plan_raw)
    except Exception as e:
        # Fallback to a minimal safe playbook plan if parsing fails.
        minimal = {
            "workspace": {"name": "lab1", "attach": None},
            "playbook_yaml": "version: 1\nname: seedops_minimal\ndefaults:\n  selector: {}\nsteps:\n  - action: workspace_refresh\n    id: refresh\n  - action: routing_bgp_summary\n    id: bgp\n    save_as: bgp_summary\n",
            "follow_job": True,
            "download_artifacts": False,
            "artifacts_dir": "./seedops_artifacts",
            "notes": f"Planner failed; using minimal fallback. ({e})",
        }
        plan = SeedOpsPlan.model_validate(minimal)
        plan_raw = minimal

    # For display, also provide a compact step list.
    plan_steps = [
        f"ensure_workspace(name={plan.workspace.name})",
    ]
    if plan.workspace.attach:
        if plan.workspace.attach.type == "compose":
            plan_steps.append(f"workspace_attach_compose(output_dir={plan.workspace.attach.output_dir})")
        else:
            plan_steps.append(f"workspace_attach_labels(name_regex={plan.workspace.attach.name_regex})")
    plan_steps.append("playbook_validate(playbook_yaml=...)")
    plan_steps.append("playbook_run(...)")
    if plan.follow_job:
        plan_steps.append("follow_job(job_get/job_steps_list)")
    if plan.download_artifacts:
        plan_steps.append("download_artifacts(artifact_read_chunk)")

    return {
        "seedops_plan": plan.model_dump(),
        "plan": json.dumps(plan_raw, indent=2, ensure_ascii=False),
        "plan_steps": plan_steps,
        "current_step_index": 0,
        "messages": state["messages"] + [{"role": "assistant", "content": "SeedOps plan generated"}],
    }
