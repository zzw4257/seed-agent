"""Skill executor node for PATTERN requests."""

from __future__ import annotations

import json
import re
from typing import Any, Dict

from llm import get_completion

from agent.skills import load_skill, render_to_plan_steps


_INT_RE = re.compile(r"(?<!\\d)(\\d{1,10})(?!\\d)")


SKILL_PARAM_PROMPT = """You are extracting parameters for a YAML skill template.

Skill: {skill_name}
Required parameters: {required}
Optional parameters with defaults: {optional}

User request: {request}

Output ONLY a JSON object mapping parameter names to values.
Use integers for numeric params, strings for others.
"""


def _heuristic_params(required: list[str], request: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "asn" in required:
        m = _INT_RE.search(request)
        if m:
            out["asn"] = int(m.group(1))
    return out


def skill_executor_node(state: Dict[str, Any]) -> Dict[str, Any]:
    skill_name = state.get("skill_match")
    if not skill_name:
        return {"error_message": "No skill_match provided", "is_complete": True}

    skill = load_skill(str(skill_name))
    if skill is None:
        return {"error_message": f"Unknown skill: {skill_name}", "is_complete": True}

    required = skill.get_required_params()
    optional = [p.name for p in skill.parameters if not p.required]

    params: dict[str, Any] = {}
    params.update(_heuristic_params(required, state.get("user_request", "")))

    missing = [p for p in required if p not in params]
    if missing:
        messages = [
            {
                "role": "system",
                "content": SKILL_PARAM_PROMPT.format(
                    skill_name=skill.name,
                    required=required,
                    optional=optional,
                    request=state.get("user_request", ""),
                ),
            },
            {"role": "user", "content": "Extract parameters."},
        ]
        try:
            resp = get_completion(messages).strip()
        except Exception:
            resp = ""
        try:
            data = json.loads(resp)
            if isinstance(data, dict):
                params.update(data)
        except Exception:
            pass

    # Render to plan steps (strings)
    try:
        steps = render_to_plan_steps(skill, params)
    except Exception as e:
        return {
            "error_message": f"Failed to render skill '{skill.name}': {e}",
            "is_complete": True,
        }
    plan = "\n".join([f"{i+1}. {s}" for i, s in enumerate(steps)])
    return {
        "plan": plan,
        "plan_steps": steps,
        "current_step_index": 0,
        "messages": state["messages"] + [{"role": "assistant", "content": f"Using skill: {skill.name}"}],
    }
