"""Designer node for SeedOps (operate already-running networks)."""

from __future__ import annotations

import json
from typing import Any, Dict

from agent.state import DesignDocument, WorkflowPhase


SEEDOPS_DESIGN_PROMPT = """You are an operations architect for SEED Emulator SeedOps.

The user request is about operating an already-running network (not building topology).

Create a structured design document as JSON:
{
  "title": "...",
  "objective": "...",
  "topology_summary": "What we assume about the running network and how we'll attach",
  "planned_steps": ["High level steps, not raw tool calls"],
  "risks_or_notes": ["Any prerequisites, risks, missing info questions"],
  "estimated_containers": 0
}

Focus on:
- Workspace strategy (name, attach via compose output_dir or labels scan)
- Inventory refresh and selector strategy
- Which checks/actions to run (BGP summary, logs, exec, evidence/pcap capture, jobs/collector)
- Artifact handling (save_as + downloads)

If critical inputs are missing (e.g. output_dir), put them into risks_or_notes as questions."""


def seedops_designer_node(state: dict) -> Dict[str, Any]:
    from llm.provider import get_completion

    user_request = state["user_request"]
    messages = [
        {"role": "system", "content": SEEDOPS_DESIGN_PROMPT},
        {"role": "user", "content": user_request},
    ]

    try:
        content = get_completion(messages)
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0]
        elif "```" in content:
            content = content.split("```")[1].split("```")[0]

        data = json.loads(content.strip())
        design = DesignDocument(
            title=str(data.get("title", "SeedOps Design")),
            objective=str(data.get("objective", user_request)),
            topology_summary=str(data.get("topology_summary", "")),
            planned_steps=list(data.get("planned_steps", []) or []),
            risks_or_notes=list(data.get("risks_or_notes", []) or []),
            estimated_containers=int(data.get("estimated_containers", 0) or 0),
        )
        return {
            "design": design.model_dump(),
            "phase": WorkflowPhase.AWAITING_CONFIRMATION.value,
            "messages": state["messages"] + [{"role": "assistant", "content": f"SeedOps design created: {design.title}"}],
        }
    except Exception as e:
        return {
            "design": DesignDocument(
                title="Failed to generate SeedOps design",
                objective=user_request,
                risks_or_notes=[f"Design generation error: {str(e)}"],
            ).model_dump(),
            "phase": WorkflowPhase.AWAITING_CONFIRMATION.value,
            "error_message": f"SeedOps design generation warning: {str(e)}",
        }

