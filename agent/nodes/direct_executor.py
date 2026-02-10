"""Direct executor for SIMPLE/QUERY requests.

This node turns a user request into a single tool call step.
It is used to avoid running the full planner for one-off actions.
"""

from __future__ import annotations

import re
from typing import Any, Dict

from llm import get_completion


_TOOL_CALL_RE = re.compile(r"^\s*\w+\s*\(.*\)\s*$", re.DOTALL)


DIRECT_SYSTEM_PROMPT = """You are a SEED Emulator automation assistant.

Convert the user request into EXACTLY ONE MCP tool call using the available tools.

Rules:
- Output ONLY the tool call, no numbering, no explanations.
- Use quotes for strings, integers without quotes.
- Prefer a read-only query tool if the user asked a query.
"""


def direct_executor_node(state: Dict[str, Any]) -> Dict[str, Any]:
    user_request = state["user_request"]

    # If the user already provided a tool call, accept it.
    if _TOOL_CALL_RE.match(user_request.strip()):
        step = user_request.strip()
        return {
            "plan": f"1. {step}",
            "plan_steps": [step],
            "current_step_index": 0,
            "messages": state["messages"] + [{"role": "assistant", "content": f"Direct tool call: {step}"}],
        }

    from mcp_client import get_client

    client = get_client()
    tool_descriptions = client.get_tool_descriptions()

    messages = [
        {"role": "system", "content": DIRECT_SYSTEM_PROMPT + "\n\n" + tool_descriptions},
        {"role": "user", "content": user_request},
    ]
    try:
        raw = get_completion(messages).strip()
    except Exception as e:
        return {
            "error_message": f"Direct executor requires LLM to translate request into a tool call. "
            f"Provide an explicit tool call like `workspace_list()` or configure an LLM key. ({e})",
            "is_complete": True,
        }

    # Accept the first tool-call-like line if the model returned extra text.
    step = ""
    for line in [l.strip() for l in raw.splitlines() if l.strip()]:
        if _TOOL_CALL_RE.match(line):
            step = line
            break
    if not step and _TOOL_CALL_RE.match(raw):
        step = raw

    if not step:
        return {
            "error_message": f"Direct executor produced an invalid tool call: {raw[:200]!r}",
            "is_complete": True,
        }

    return {
        "plan": f"1. {step}",
        "plan_steps": [step],
        "current_step_index": 0,
        "messages": state["messages"] + [{"role": "assistant", "content": f"Direct plan: {step}"}],
    }
